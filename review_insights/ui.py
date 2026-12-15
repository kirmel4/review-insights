"""Presentation helpers. All source and model text is escaped before HTML rendering."""

from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from time import time

from review_insights.models import AnalysisPreview, CollectionResult
from review_insights.selection import normalize_text


APP_CSS = "<style>" + Path(__file__).with_name("workspace.css").read_text(encoding="utf-8") + "</style>"

_BRAND = '<span class="ri-mark" aria-hidden="true">R</span><strong>Review Insights</strong>'
AUTH_BRAND_HTML = f'<div class="ri-auth-brand">{_BRAND}</div>'
SIDEBAR_HTML = f'<div class="ri-sidebar-brand">{_BRAND}</div>'


@dataclass
class ProcessView:
    stage: int = 0
    label: str = "Собираем отзывы…"
    started_at: float = field(default_factory=time)
    finished_at: float | None = None
    failed: bool = False
    cached: bool = False
    completed: bool = False

    def update(self, label: str) -> None:
        self.label = label
        if label.startswith("Анализируем"):
            self.stage = 1
        elif label.startswith(("Проверяем", "Модель исправляет")):
            self.stage = 2

    def complete(self, *, cached: bool = False) -> None:
        self.cached = cached
        self.completed = True
        self.finished_at = time()
        self.stage = 3
        self.label = "Сохранённый отчёт открыт" if cached else "Анализ завершён"

    def fail(self) -> None:
        self.failed = True
        self.finished_at = time()
        self.label = "Не удалось завершить этап. Подробности ниже."


def render_process(view: ProcessView) -> str:
    """Isolated iframe: a real elapsed clock and animations, no external assets."""
    if view.cached:
        return '<div style="font:15px Segoe UI,sans-serif;color:#1a766d;padding:18px 0">📂 Сохранённый отчёт открыт · без повторного сбора и анализа</div>'
    steps = []
    for index, (icon, title, detail) in enumerate([
        ("🔎", "Сбор", "Получаем отзывы"),
        ("🧠", "Анализ", "Находим темы"),
        ("🔍", "Сверка", "Отчёт и отзывы"),
        ("✅", "Отчёт", "Готов к чтению"),
    ]):
        state = "waiting"
        if index < view.stage or view.completed:
            state = "done"
        elif index == view.stage:
            state = "error" if view.failed else "active"
        current = ' aria-current="step"' if state in {"active", "error"} else ""
        steps.append(
            f'<li data-step="{index}" data-state="{state}"{current}>'
            f'<span class="node">{icon}</span><div><strong>{title}</strong><small>{detail}</small></div></li>'
        )
    frozen = int(((view.finished_at or time()) - view.started_at))
    running = "false" if view.finished_at else "true"
    note = {
        0: "До 200 доступных отзывов. Первые тексты появятся ниже по мере загрузки.",
        1: "Модель читает до 50 отзывов. Обычно это несколько минут; до 5 минут на ответ.",
        2: "Сравниваем цитаты из отчёта с исходными отзывами и проверяем ссылки. При расхождении модель исправит черновик — до 5 минут.",
        3: "Выводы и подтверждающие цитаты — ниже. Отчёт можно скачать.",
    }[view.stage]
    if view.failed:
        note = "Повторный запуск доступен через форму. Предыдущий сохранённый отчёт можно открыть отдельно."
    return """<!doctype html><html lang="ru"><head><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;color:#20202c;font:15px 'Segoe UI',sans-serif;background:transparent}
.panel{border:1px solid #e4e4ed;background:white;border-radius:18px;padding:20px 22px}
ol{display:grid;grid-template-columns:repeat(4,1fr);list-style:none;padding:0;margin:0 0 22px}
li{position:relative;display:flex;gap:10px;align-items:center;color:#6a7c92}
li:not(:last-child):after{content:'';position:absolute;left:42px;right:10px;top:18px;height:2px;background:#e2e9f2;z-index:0}
li[data-state=done]:after{background:#1a766d;transform-origin:left;animation:connect .55s ease-out}
.node{position:relative;z-index:1;display:grid;place-items:center;width:38px;height:38px;border-radius:50%;background:#edf2f8;border:2px solid #e0e7f0;flex-shrink:0}
li div{position:relative;z-index:1;background:white;padding-right:8px}strong{display:block;font-size:15px}small{display:block;font-size:11px;margin-top:3px}
li[data-state=active],li[data-state=done]{color:#1a766d}
li[data-state=active] .node{border-color:#1a766d;background:#e8f4f0;animation:pulse 2s ease-in-out infinite}
li[data-state=done] .node{border-color:#1a766d;background:#e8f4f0}
li[data-state=error]{color:#ae343f}li[data-state=error] .node{border-color:#ae343f;background:#fff0f1}
.status{display:flex;justify-content:space-between;gap:12px;align-items:start}.label{font-weight:650}.timer{font-variant-numeric:tabular-nums;white-space:nowrap;color:#656577;font-size:13px}
p{color:#656577;font-size:13px;line-height:1.5;margin:7px 0 0}
@keyframes pulse{50%{box-shadow:0 0 0 6px #1a766d13}}@keyframes connect{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
@media(max-width:600px){.panel{padding:16px 12px}li{flex-direction:column;gap:6px;text-align:center}li div{padding:0}li small{display:none}li:not(:last-child):after{left:50%;right:-50%}strong{font-size:13px}ol{margin-bottom:18px}.status{flex-wrap:wrap}}
</style></head><body><section class="panel" aria-label="Ход анализа"><ol>""" + "".join(steps) + f"""</ol>
<div class="status"><span class="label" role="status">{escape(view.label)}</span><span class="timer">Прошло <span id="clock"></span></span></div>
<p>{escape(note)}</p></section><script>
const start={view.started_at * 1000:.0f}, frozen={max(frozen, 0)}, running={running};
function tick(){{const n=running?Math.max(0,Math.floor((Date.now()-start)/1000)):frozen;document.getElementById('clock').textContent=Math.floor(n/60)+':'+String(n%60).padStart(2,'0');}}
tick();if(running)setInterval(tick,1000);
</script></body></html>"""


def render_preview(collection: CollectionResult) -> str:
    samples = []
    for review in collection.reviews[-3:]:
        rating = f"⭐ {review.rating}/5" if review.rating is not None else "Без оценки"
        text = review.text[:260] + ("…" if len(review.text) > 260 else "")
        samples.append(
            f'<article><small>{escape(rating)} · {escape(review.date_label or "Дата не указана")}</small>'
            f'<p>{escape(text)}</p></article>'
        )
    return (
        '<section class="ri-preview" aria-label="Превью собранных отзывов">'
        f'<div class="ri-preview-head"><span>💬 {escape(collection.org_name or "Отзывы из карточки")}</span>'
        f'<span>Собрано: {len(collection.reviews)}</span></div>'
        '<p class="ri-preview-note">Фрагменты реальных отзывов. Это ещё не выводы анализа.</p>'
        + "".join(samples) + '</section>'
    )


def text_html(value: str, *, css_class: str = "ri-copy") -> str:
    return f'<div class="{css_class}">{escape(value)}</div>'


def render_analysis_preview(event: AnalysisPreview) -> str:
    """One real checkpoint per stage; never generate fake intermediate insights."""
    selected = event.selected_reviews
    if event.stage == "analysis":
        high = sum(review.rating is not None and review.rating >= 4 for review in selected)
        middle = sum(review.rating == 3 for review in selected)
        low = sum(review.rating is not None and review.rating <= 2 for review in selected)
        unknown = sum(review.rating is None for review in selected)
        stats = [f"Отобрано: {len(selected)}", f"4–5 звёзд: {high}", f"3 звезды: {middle}", f"1–2 звезды: {low}"]
        if unknown:
            stats.append(f"Без оценки: {unknown}")
        return (
            '<section class="ri-stage-preview" aria-label="Первый срез анализа">'
            '<h4>🧩 Первый срез готов</h4>'
            '<p>Полные тексты отобраны для анализа. Модель ищет повторяющиеся темы, сильные стороны и проблемы.</p>'
            '<div class="ri-stage-stats">' + ''.join(f'<span>{escape(value)}</span>' for value in stats) + '</div>'
            '<p class="ri-stage-note">Это подсчёт оценок только в выбранных отзывах, а не вывод ИИ. Смысл текста может отличаться от оценки. Черновик появится после ответа модели.</p></section>'
        )
    draft = event.draft
    verified = event.stage == "verified"
    title = "✓ Сверка завершена" if verified else "🔍 Сверяем отчёт с отзывами"
    parts = [f'<section class="ri-stage-preview" aria-label="Превью сверки"><h4>{title}</h4>']
    if event.issue:
        parts.append(f'<p class="ri-stage-note">Нашли расхождение: {escape(event.issue)} Модель исправляет ответ.</p>')
    if draft is None:
        parts.append('<p>Ответ модели получен, но готового черновика пока нет. Исправляем структуру ответа.</p></section>')
        return ''.join(parts)
    quote_pairs = [(evidence, next((review for review in selected if review.review_id == evidence.review_id), None))
                   for theme in draft.themes for evidence in theme.evidence]
    matched = sum(review is not None and bool(normalize_text(evidence.quote)) and normalize_text(evidence.quote) in normalize_text(review.text)
                  for evidence, review in quote_pairs)
    parts.append(f'<div class="ri-stage-stats"><span>Тем в черновике: {len(draft.themes)}</span><span>Совпало цитат: {matched} из {len(quote_pairs)}</span></div>')
    parts.append('<p class="ri-stage-note">Сравниваем выдержки, которые ИИ включил в отчёт, с соответствующими исходными отзывами. Проверяем также ссылки на темы и учёт выбранных отзывов.</p>')
    label = 'Проверенный вывод' if verified else 'Черновик ИИ · ещё не итог'
    summary = draft.summary[:500] + ('…' if len(draft.summary) > 500 else '')
    parts.append(f'<div class="ri-draft"><span class="ri-draft-label">{label}</span><p>{escape(summary)}</p></div>')
    if quote_pairs:
        # Prefer a mismatch so the user can understand why a repair is taking time.
        evidence, review = next(((e, r) for e, r in quote_pairs if r is None or normalize_text(e.quote) not in normalize_text(r.text)), quote_pairs[0])
        matches = review is not None and normalize_text(evidence.quote) in normalize_text(review.text)
        source = 'Указанный отзыв не найден в выборке.'
        if review is not None:
            original = normalize_text(review.text)
            location = original.find(normalize_text(evidence.quote))
            start = max(0, location - 55) if location >= 0 else 0
            source = ('…' if start else '') + original[start:start+350] + ('…' if len(original) > start+350 else '')
        parts.append(f'<div class="ri-compare"><div><small>Цитата в отчёте</small><p>{escape(evidence.quote)}</p></div><div><small>Исходный отзыв</small><p>{escape(source)}</p></div></div>')
        result = 'Дословное совпадение найдено' if matches else 'Не найдено дословного совпадения'
        parts.append(f'<p class="{"ri-match" if matches else "ri-mismatch"}">{result}</p>')
    parts.append('<p class="ri-stage-note">Сверка подтверждает опору отчёта на отзывы, а не правдивость описанных в них событий.</p></section>')
    return ''.join(parts)
