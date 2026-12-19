import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowUp, BarChart3, Check, ChevronDown, Download, ExternalLink, FileText,
  Cross, Layers, LoaderCircle, LogOut, MapPin, Menu, Minus, Plus, Star, Store, Trash2, Utensils, X,
} from "lucide-react";
import "./styles.css";

const reportKey = ({ kind, id }) => `${kind}/${id}`;
const reportPath = (item) => `/api/reports/${reportKey(item)}`;
const number = new Intl.NumberFormat("ru");
const date = new Intl.DateTimeFormat("ru", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Europe/Moscow",
});

async function api(path, body, signal) {
  const options = body === undefined ? { signal } : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Запрос не выполнен.");
  return data;
}

function Brand() {
  return <div className="brand"><div className="mark"><BarChart3 size={20} /></div><strong>Review Insights</strong></div>;
}

function Entry({ onLogin }) {
  const [signup, setSignup] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    if (signup && form.password !== form.confirm) {
      setError("Пароли не совпадают.");
      return;
    }
    delete form.confirm;
    setBusy(true);
    setError("");
    try {
      const { user } = await api(signup ? "/api/register" : "/api/login", form);
      onLogin(user);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <main className="entry-screen">
    <section className="entry-card rise">
      <Brand />
      <h1>{signup ? "Создать аккаунт" : "Войти в кабинет"}</h1>
      <form className="entry-form" key={String(signup)} onSubmit={submit}>
        <label>Логин<input name="username" required autoComplete="username" maxLength={40} /></label>
        <label>Пароль<input name="password" type="password" required minLength={signup ? 12 : undefined}
          maxLength={256} autoComplete={signup ? "new-password" : "current-password"} /></label>
        {signup && <label>Повторите пароль<input name="confirm" type="password" required autoComplete="new-password" /></label>}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{signup ? "Зарегистрироваться" : "Войти"}</button>
      </form>
      <button className="text-button" disabled={busy} onClick={() => { setSignup(!signup); setError(""); }}>
        {signup ? "Уже есть аккаунт? Войти" : "Создать аккаунт"}
      </button>
    </section>
  </main>;
}

function Sidebar({ user, history, mode, selected, mobile, close, navigate, open, onDelete, logout }) {
  return <>
    {mobile && <button className="sidebar-overlay" aria-label="Закрыть меню" onClick={close} />}
    <aside className={`sidebar ${mobile ? "is-open" : ""}`}>
      <Brand />
      <nav className="navigation" aria-label="Анализ">
        <button className="new-report" onClick={() => navigate("quick")}><Plus size={19} /> Новый анализ</button>
        <button className="nav-item" data-active={mode === "bulk" && !selected || undefined}
          onClick={() => navigate("bulk")}><Layers size={17} /> Большой массив</button>
        <button className="nav-item" data-active={mode === "compare" || undefined}
          onClick={() => navigate("compare")}><BarChart3 size={17} /> Сравнение</button>
      </nav>
      <div className="history-title">История отчётов</div>
      <div className="history">
        {!history.length && <p className="history-empty">Здесь появятся сохранённые анализы.</p>}
        {history.map((item) => <div key={reportKey(item)} className="history-row"
          data-active={selected && reportKey(selected) === reportKey(item) || undefined}>
          <button className="history-item" onClick={() => open(item)} title={item.title}>
            {item.kind === "bulk" ? <Layers size={17} /> : <FileText size={17} />}
            <span>{item.title}{item.kind === "bulk" && <small>Полный анализ</small>}</span>
          </button>
          <button className="icon-btn delete-report" aria-label={`Удалить анализ «${item.title}»`}
            title="Удалить анализ" onClick={() => onDelete(item)}><Trash2 size={16} /></button>
        </div>)}
      </div>
      <div className="account">
        <span className="account-avatar" aria-hidden="true">{user[0].toUpperCase()}</span>
        <div><strong>{user}</strong><small>Личный кабинет</small></div>
        <button className="icon-btn" onClick={logout} title="Выйти" aria-label="Выйти"><LogOut size={18} /></button>
      </div>
    </aside>
  </>;
}

function Composer({ mode, onSubmit, disabled }) {
  const [url, setUrl] = useState("");
  return <form className="composer" onSubmit={(event) => {
    event.preventDefault();
    if (url.trim() && !disabled) onSubmit(url.trim(), mode);
  }}>
    <input type="text" inputMode="url" aria-label="Ссылка на Яндекс Карты" placeholder="Ссылка на Яндекс Карты"
      value={url} onChange={(event) => setUrl(event.target.value)} required />
    <button className="send" disabled={disabled || !url.trim()} title="Проанализировать" aria-label="Проанализировать">
      <ArrowUp size={21} />
    </button>
  </form>;
}

function Progress({ job }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const stages = [
    ["collect", "Собираем отзывы"],
    ["analyze", "Анализируем отзывы"],
    ["verify", "Готовим отчёт"],
  ];
  const current = stages.findIndex(([id]) => id === job.stage);
  const complete = job.state === "done";
  const seconds = Math.max(0, Math.floor(now / 1000 - job.started));
  const elapsed = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return <section className="progress-card rise" aria-label="Ход анализа">
    <header className="progress-heading">
      <h2>Анализируем…</h2>
      <time dateTime={`PT${seconds}S`} aria-label={`Прошло ${elapsed}`}>{elapsed}</time>
    </header>
    <span className="prompt-link" title={job.url}>{job.url}</span>
    <ol className="progress-steps" aria-label="Этапы">
      {stages.map(([id, title], index) => {
        const status = complete || index < current ? "done" : index === current ? "active" : "waiting";
        const label = { done: "Готово", active: "В работе" }[status];
        return <li key={id} data-state={status} aria-current={status === "active" ? "step" : undefined}>
          <span className="step-marker" aria-hidden="true">
            {status === "done" ? <Check size={17} /> : status === "active" ? <LoaderCircle size={16} className="spin" /> : index + 1}
          </span>
          <div><strong>{title}</strong>{label && <small>{label}</small>}</div>
        </li>;
      })}
    </ol>
    {!complete && seconds >= 120 && <p className="progress-hint">
      {job.kind === "bulk" ? "Большой массив обрабатывается по частям. Готовые части сохраняются по мере анализа."
        : "Модель может отвечать несколько минут. Проверка цитат иногда требует повторного запроса."}
    </p>}
  </section>;
}

function Themes({ title, themes, tone }) {
  if (!themes.length) return null;
  return <section className="themes" data-tone={tone}>
    <h3>{tone && <span className="theme-sign" aria-hidden="true">
      {tone === "positive" ? <Plus size={14} /> : <Minus size={14} />}
    </span>}{title}</h3>
    {[...themes].sort((a, b) => b.supporting_review_ids.length - a.supporting_review_ids.length).map((theme) =>
      <details className="theme" key={theme.theme_id}>
        <summary><span>{theme.title}</span><b title="Подтверждающих отзывов">{new Set(theme.supporting_review_ids).size}</b>
          <ChevronDown size={16} /></summary>
        <div className="evidence">
          <p>{theme.explanation}</p>
          {theme.evidence.map((item, index) => <blockquote key={index}>
            {item.quote}
            {(item.date || item.rating) && <cite>{[item.date, item.rating && `${item.rating} из 5`].filter(Boolean).join(" · ")}</cite>}
          </blockquote>)}
        </div>
      </details>)}
  </section>;
}

function Overview({ part }) {
  return <>
    <p className="summary">{part.summary}</p>
    <div className="theme-grid">
      <Themes title="Что хвалят" tone="positive" themes={part.themes.filter((theme) => theme.scope === "place" && theme.kind === "strength")} />
      <Themes title="На что жалуются" tone="negative" themes={part.themes.filter((theme) => theme.scope === "place" && theme.kind === "problem")} />
    </div>
    <Themes title="О сети и других филиалах" themes={part.themes.filter((theme) => theme.scope === "network_or_other")} />
    <Themes title="Без привязки к филиалу" themes={part.themes.filter((theme) => theme.scope === "unclear")} />
  </>;
}

function Recommendations({ part }) {
  return <div className="recommendations">
    {part.actions.map((item, index) => <section key={`action-${index}`}><h3>{item.title}</h3><p>{item.next_step}</p></section>)}
    {!!part.marketing_hypotheses.length && <h3>Гипотезы для проверки</h3>}
    {part.marketing_hypotheses.map((item, index) => <section key={`idea-${index}`}>
      <h3>{item.hypothesis}</h3><p>{item.experiment}</p><small>{item.metric}</small>
    </section>)}
    {!part.actions.length && !part.marketing_hypotheses.length && <p>В этом отчёте нет рекомендаций.</p>}
  </div>;
}

function ReportHeader({ report }) {
  const place = `${report.category || ""} ${report.title || ""}`.toLowerCase();
  const PlaceIcon = /аптек|pharmacy/.test(place) ? Cross
    : /ресторан|кафе|кофейн|restaurant|cafe/.test(place) ? Utensils
    : /магазин|магаз|store/.test(place) ? Store : MapPin;
  const rating = report.rating == null ? null : number.format(report.rating);
  return <header className="report-header">
    <div className="place-heading">
      <div className="place-icon" aria-hidden="true"><PlaceIcon size={28} strokeWidth={1.7} /></div>
      <div className="place-info">
        <div className="place-title">
          <h1>{report.title}</h1>
          {rating !== null && <span className="place-rating" title="Оценка на Яндекс Картах"
            aria-label={`Оценка на Яндекс Картах: ${rating} из 5`}>
            <Star size={15} aria-hidden="true" /> {rating}
          </span>}
        </div>
        <p className="place-address">{report.address || (
          <a href={report.url} target="_blank" rel="noreferrer">Адрес на Яндекс Картах</a>
        )}</p>
      </div>
    </div>
    <div className="report-actions">
      <a className="icon-btn" href={report.url} target="_blank" rel="noreferrer" aria-label="Карточка организации" title="Карточка организации"><ExternalLink size={19} /></a>
      <a className="icon-btn" href={reportPath(report) + "/download"} aria-label="Скачать отчёт" title="Скачать отчёт"><Download size={19} /></a>
    </div>
  </header>;
}

function Report({ report, start, working }) {
  const [section, setSection] = useState("overview");
  const [batch, setBatch] = useState(0);
  const part = report.parts[batch] || report.parts[0];
  const tabs = [["overview", "Обзор"], ["recommendations", "Рекомендации"], ["details", "Данные"]];
  if (report.kind === "bulk") tabs.push(["trends", "Темы во времени"]);
  return <article className="report rise">
    <ReportHeader report={report} />
    {!report.complete && <div className="notice">
      Полный анализ можно продолжить с сохранённой части.
      <button className="secondary" disabled={working} onClick={() => start(report.url, "bulk")}>Продолжить</button>
    </div>}
    {["deadline", "blocked", "rate_limited", "load_error", "layout_changed"].includes(report.stop_reason)
      && <p className="notice">Сбор остановился раньше времени. Отчёт охватывает доступную часть отзывов.</p>}
    <div className="report-controls">
      <nav className="tabs" aria-label="Разделы отчёта">
        {tabs.map(([id, label]) => <button key={id} type="button" aria-current={section === id ? "true" : undefined}
          onClick={() => setSection(id)}>{label}</button>)}
      </nav>
      {report.parts.length > 1 && <select aria-label="Часть отчёта" value={batch}
        onChange={(event) => setBatch(Number(event.target.value))}>
        {report.parts.map((_, index) => <option value={index} key={index}>Часть {index + 1}</option>)}
      </select>}
    </div>
    <div className="report-section rise" key={`${section}-${batch}`}>
      {section === "overview" && (part ? <Overview part={part} /> : <p>Пока нет готовых частей.</p>)}
      {section === "recommendations" && part && <Recommendations part={part} />}
      {section === "details" && <>
        <dl className="facts">
          <div><dt>Дата сбора</dt><dd>{date.format(new Date(report.collected_at))} МСК</dd></div>
          <div><dt>Проанализировано</dt><dd>{number.format(report.analyzed)} из {number.format(report.collected)} собранных</dd></div>
          <div><dt>Период отзывов</dt><dd>{report.period?.join(" — ") || "Не указан"}</dd></div>
          <div><dt>Отзывов на карточке</dt><dd>{report.source_review_count == null ? "—" : number.format(report.source_review_count)}</dd></div>
          <div><dt>Модель</dt><dd>{report.model}</dd></div>
          {part && <div><dt>Проверено цитат</dt><dd>{part.themes.reduce((total, theme) => total + theme.evidence.length, 0)}</dd></div>}
        </dl>
        {!!report.warnings.length && <ul>{report.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
        {!!part?.excluded_reviews.length && <details className="theme"><summary>Исключённые отзывы ({part.excluded_reviews.length})</summary>
          <ul>{part.excluded_reviews.map((item) => <li key={item.review_id}>{item.review_id} · {item.reason === "off_topic" ? "Не по теме" : "Мало информации"}</li>)}</ul>
        </details>}
      </>}
      {section === "trends" && (report.trends.length ? <div className="table-scroll"><table>
        <thead><tr><th>Месяц</th><th>Тема</th><th>Отзывов</th></tr></thead>
        <tbody>{report.trends.map((row) => <tr key={`${row.month}-${row.title}`}>
          <td>{row.month}</td><td>{row.title}</td><td>{row.count}</td>
        </tr>)}</tbody>
      </table></div> : <p>У подтверждающих отзывов нет дат публикации.</p>)}
    </div>
  </article>;
}

function Compare({ history }) {
  const items = history.filter((item) => item.complete);
  const itemKey = (item) => `${item.kind}:${item.id}`;
  const [pair, setPair] = useState(["", ""]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const available = new Set(items.map(itemKey));
  const shown = result?.every((item) => available.has(itemKey(item))) ? result : null;

  async function submit(event) {
    event.preventDefault();
    setError("");
    setResult(null);
    setBusy(true);
    try {
      const selected = pair.map((key) => items.find((item) => itemKey(item) === key));
      const reports = await Promise.all(selected.map((item) => api(reportPath(item))));
      if (reports.some((item) => !item.complete)) throw new Error("Для сравнения нужны завершённые отчёты.");
      setResult(reports);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="report compare rise">
    <h1>Сравнение организаций</h1>
    {items.length < 2 ? <p className="notice">Сначала сохраните анализы двух организаций.</p> :
      <form className="compare-form" onSubmit={submit}>
        {pair.map((id, index) => <label key={index}>{index === 0 ? "Первая организация" : "Вторая организация"}
          <select value={available.has(id) ? id : ""} onChange={(event) =>
            setPair(pair.map((old, i) => i === index ? event.target.value : old))} required>
            <option value="">Выберите отчёт</option>
            {items.map((item) => <option key={itemKey(item)} value={itemKey(item)} disabled={pair[1 - index] === itemKey(item)}>
              {item.title} · {item.kind === "quick" ? "быстрый" : "большой массив"}
            </option>)}
          </select>
        </label>)}
        <button className="primary" disabled={busy || pair.some((id) => !available.has(id))}>Сравнить</button>
      </form>}
    {error && <p className="error" role="alert">{error}</p>}
    {shown && <div className="theme-grid">{shown.map((item) => <section className="comparison-card" key={itemKey(item)}>
      <h3>{item.title}</h3>
      <p>{item.analyzed} из {item.collected} отзывов · {item.average_rating ?? "—"} из 5 в выборке</p>
      {["strength", "problem"].map((kind) => <div key={kind}>
        <h4>{kind === "strength" ? "Что хвалят" : "На что жалуются"}</h4>
        <ul>{[...new Set(item.parts.flatMap((part) => part.themes.filter((theme) => theme.kind === kind && theme.scope === "place").map((theme) => theme.title)))]
          .map((title) => <li key={title}>{title}</li>)}</ul>
      </div>)}
    </section>)}</div>}
    {shown && <p className="notice">Темы о сети и других филиалах исключены. Близкие по смыслу темы с разными названиями показаны отдельно.</p>}
  </section>;
}

function DeleteDialog({ item, close, confirm }) {
  const dialog = useRef(null);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { dialog.current.showModal(); }, []);
  return <dialog ref={dialog} onCancel={(event) => { event.preventDefault(); if (!deleting) close(); }}>
    <h2>Удалить анализ?</h2>
    <p>Результаты анализа «{item.title}» будут удалены из истории.</p>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="dialog-actions">
      <button className="secondary" autoFocus disabled={deleting} onClick={close}>Отмена</button>
      <button className="danger" disabled={deleting} onClick={async () => {
        setDeleting(true);
        try { await confirm(); } catch (failure) { setError(failure.message); setDeleting(false); }
      }}>Удалить</button>
    </div>
  </dialog>;
}

function Workspace({ user, onLogout }) {
  const [history, setHistory] = useState([]);
  const [mode, setMode] = useState("quick");
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useState(null);
  const [mobile, setMobile] = useState(false);
  const [deleting, setDeleting] = useState(null);
  const [job, setJob] = useState(null);
  const [pending, setPending] = useState(false);
  const [showProgress, setShowProgress] = useState(false);
  const [error, setError] = useState("");
  const [formKey, setFormKey] = useState(0);
  const viewport = useRef(null);

  async function refreshHistory() {
    const data = await api("/api/history");
    setHistory(data.items);
  }
  useEffect(() => {
    refreshHistory().catch((failure) => setError(failure.message));
    api("/api/analysis").then(({ job: active }) => {
      if (active?.state === "working") {
        setJob(active);
        setMode(active.kind);
        setShowProgress(true);
      }
    }).catch((failure) => setError(failure.message));
  }, []);

  useEffect(() => {
    setReport(null);
    if (!selected) return;
    const controller = new AbortController();
    api(reportPath(selected), undefined, controller.signal).then(setReport)
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [selected]);

  const working = job?.state === "working";
  useEffect(() => {
    if (!working) return;
    let active = true;
    let timer;
    async function poll() {
      try {
        const { job: state } = await api("/api/analysis");
        if (!active) return;
        if (state?.state === "working") {
          setJob(state);
          timer = setTimeout(poll, 1200);
          return;
        }
        setJob(state);
        refreshHistory().catch((failure) => setError(failure.message));
        if (state?.state !== "done") {
          setShowProgress(false);
          if (showProgress && state?.state === "failed") setError(state.progress);
        }
      } catch {
        if (active) timer = setTimeout(poll, 3000);
      }
    }
    timer = setTimeout(poll, 900);
    return () => { active = false; clearTimeout(timer); };
  }, [working, showProgress]);

  useEffect(() => {
    if (!showProgress || job?.state !== "done") return;
    const timer = setTimeout(() => open(job), job.stage === "cached" ? 0 : 650);
    return () => clearTimeout(timer);
  }, [job, showProgress]);

  function navigate(next) {
    setError("");
    setMode(next);
    setSelected(null);
    setFormKey((key) => key + 1);
    setShowProgress(false);
    setMobile(false);
    viewport.current?.scrollTo(0, 0);
  }
  function open(item) {
    setError("");
    setMode(item.kind);
    setSelected(item);
    setShowProgress(false);
    setMobile(false);
    viewport.current?.scrollTo(0, 0);
  }
  async function start(url, kind) {
    setError("");
    setPending(true);
    try {
      const data = await api("/api/analysis", { url, kind });
      setSelected(null);
      setJob(data.job);
      setShowProgress(true);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }
  async function remove() {
    await api(reportPath(deleting) + "/delete", {});
    if (selected && reportKey(selected) === reportKey(deleting)) navigate("quick");
    setHistory((items) => items.filter((item) => reportKey(item) !== reportKey(deleting)));
    setDeleting(null);
  }
  async function logout() {
    try { await api("/api/logout", {}); onLogout(); }
    catch (failure) { setError(failure.message); }
  }

  return <div className="app-shell">
    <Sidebar {...{ user, history, mode, selected, mobile, navigate, open, logout }}
      close={() => setMobile(false)} onDelete={setDeleting} />
    <main className="workspace">
      <div className="mobile-header">
        <button className="icon-btn" onClick={() => setMobile(!mobile)} aria-label={mobile ? "Закрыть меню" : "Открыть меню"}>
          {mobile ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
      <div className="viewport" ref={viewport}>
        <div className={`content ${!selected && mode !== "compare" ? "content-home" : ""}`}>
          {error && <p className="error global-error" role="alert">{error}</p>}
          {selected ? (report ? <Report key={reportKey(report)} report={report} start={start} working={working || pending} />
            : !error && <p className="notice" role="status">Открываем отчёт…</p>)
            : mode === "compare" ? <Compare history={history} />
              : showProgress && job && job.stage !== "cached" ? <Progress job={job} />
                : <section className="welcome rise" key={mode}>
                  <div className="welcome-mark" aria-hidden="true"><BarChart3 size={33} /></div>
                  <h1>{mode === "bulk" ? "Большой массив отзывов" : <>Что будем <span>анализировать?</span></>}</h1>
                  <p>Выберите кафе, магазин или другую организацию на{" "}
                    <a href="https://yandex.ru/maps/" target="_blank" rel="noreferrer">Яндекс Картах</a>
                    {" "}и вставьте ссылку на её карточку</p>
                  {mode === "bulk" && <p>До 1000 отзывов с сохранением результата по частям.</p>}
                  <Composer key={formKey} mode={mode} onSubmit={start} disabled={pending || working} />
                  {working && !showProgress && <button className="text-button" onClick={() => {
                    setMode(job.kind); setShowProgress(true);
                  }}>Показать ход анализа</button>}
                </section>}
        </div>
      </div>
    </main>
    {deleting && <DeleteDialog item={deleting} close={() => setDeleting(null)} confirm={remove} />}
  </div>;
}

function Root() {
  const [session, setSession] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api("/api/session").then(setSession).catch(() => setError("Не удалось подключиться к сервису."));
  }, []);
  if (!session) return <main className="entry-screen"><p role="status">{error || "Загрузка…"}</p></main>;
  return session.user ? <Workspace user={session.user} onLogout={() => setSession({ ...session, user: null })} />
    : <Entry onLogin={(user) => setSession({ ...session, user })} />;
}

createRoot(document.getElementById("root")).render(<Root />);
