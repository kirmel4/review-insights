"""Minimal Streamlit interface for the Yandex Maps review MVP."""

import logging
import os
import re
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
import streamlit.components.v1 as components

from review_insights.openai_api import configure_llm
from review_insights import auth, bulk, service
from review_insights.config import LLM_TIMEOUT_S
from review_insights.models import (
    AnalysisPreview,
    CollectionError,
    EvidenceValidationError,
    ModelAccessError,
    ModelResponseError,
    ModelTimeoutError,
    UrlError,
)
from review_insights.reporting import _checked_source_url, _safe_markdown, render_markdown
from review_insights.urls import normalize_org_url
from review_insights.ui import APP_CSS, AUTH_BRAND_HTML, SIDEBAR_HTML, ProcessView, render_analysis_preview, render_preview, render_process, text_html


_MOSCOW = ZoneInfo("Europe/Moscow")


@st.cache_resource
def _pipeline_lock() -> threading.Lock:
    return threading.Lock()


def _error_message(error: Exception) -> str:
    if isinstance(error, UrlError):
        return str(error)
    if isinstance(error, CollectionError):
        return str(error)
    if isinstance(error, ModelAccessError):
        return str(error)
    if isinstance(error, ModelTimeoutError):
        return (
            f"Модель не завершила анализ за {LLM_TIMEOUT_S} секунд. "
            "Предыдущий отчёт можно открыть из истории."
        )
    if isinstance(error, ModelResponseError):
        return str(error)
    if isinstance(error, EvidenceValidationError):
        return "Отчёт не прошёл проверку цитат или ссылок на отзывы."
    return "Не удалось завершить анализ. Диагностика сохранена локально."


def _save_safe_diagnostic(error: Exception) -> bool:
    """Persist frame locations and exception type without message or locals."""
    artifacts = Path(os.environ.get("ARTIFACTS_DIR", "artifacts"))
    if not artifacts.is_absolute():
        artifacts = Path(__file__).resolve().parent / artifacts
    try:
        artifacts.mkdir(parents=True, exist_ok=True)
        frames = traceback.extract_tb(error.__traceback__)
        frame_text = "".join(
            f"  {Path(frame.filename).name}:{frame.lineno} in {frame.name}\n"
            for frame in frames
        )
        log_path = artifacts / "app-errors.log"
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(
                f"{datetime.now(timezone.utc).isoformat()} {type(error).__name__}\n"
                f"{frame_text}\n"
            )
        return True
    except OSError:
        logging.error("Could not save app diagnostic (%s)", type(error).__name__)
        return False


def _state_defaults() -> None:
    defaults = {
        "input_url": "",
        "input_revision": 0,
        "report_bundle": None,
        "report_markdown": None,
        "report_is_saved": False,
        "error_message": None,
        "process_view": None,
        "bulk_report": None,
        "bulk_error": None,
        "view": "quick",
        "compare_ids": None,
        "history_selected": None,
        "delete_pending": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _auth_gate() -> bool:
    """Keep every report action behind a local account when auth is enabled."""
    if os.environ.get("APP_AUTH_REQUIRED", "1") == "0":
        return True
    if st.session_state.get("auth_user"):
        return True
    with st.container(key="auth_card"):
        st.html(AUTH_BRAND_HTML)
        st.title("Ваш кабинет")
        st.caption("Войдите или создайте аккаунт, чтобы сохранять анализы и сравнивать результаты.")
        sign_in, sign_up = st.tabs(["Войти", "Создать аккаунт"])
        with sign_in, st.form("login_form"):
            username = st.text_input("Логин")
            password = st.text_input("Пароль", type="password")
            if st.form_submit_button("Войти", type="primary", width="stretch"):
                user_id = auth.login(username, password)
                if user_id is None:
                    st.error("Неверный логин или пароль.")
                else:
                    st.session_state.auth_user = user_id
                    st.session_state.auth_name = username.strip().lower()
                    st.rerun()
        with sign_up, st.form("registration_form"):
            new_username = st.text_input("Новый логин")
            new_password = st.text_input("Новый пароль", type="password")
            confirm_password = st.text_input("Повторите пароль", type="password")
            if st.form_submit_button("Зарегистрироваться", type="primary", width="stretch"):
                if new_password != confirm_password:
                    st.error("Пароли не совпадают.")
                else:
                    try:
                        user_id = auth.register(new_username, new_password)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state.auth_user = user_id
                        st.session_state.auth_name = new_username.strip().lower()
                        st.rerun()
    return False


@st.cache_data(show_spinner=False, max_entries=512)
def _history_title(kind: str, root_text: str, org_id: str, modified_ns: int) -> str | None:
    root = Path(root_text)
    report = (
        service.report_store.load_saved_report(org_id, root=root)
        if kind == "quick" else bulk.load_bulk(org_id, root=root)
    )
    return report.collection.org_name if report is not None else None


def _saved_entries(reports_root: Path | None, bulk_root: Path | None) -> list[tuple[str, str, str, int]]:
    entries: list[tuple[str, str, str, int]] = []
    for kind, root in (("quick", reports_root), ("bulk", bulk_root)):
        if root is None or not root.is_dir():
            continue
        try:
            paths = [path for path in root.glob("*.json") if not path.is_symlink()]
        except OSError:
            continue
        for path in paths:
            org_id = path.stem
            if not re.fullmatch(r"[0-9]{1,20}", org_id):
                continue
            try:
                modified_ns = path.stat().st_mtime_ns
            except OSError:
                continue
            title = _history_title(kind, str(root), org_id, modified_ns)
            if title is not None:
                entries.append((kind, org_id, title, modified_ns))
    return sorted(entries, key=lambda entry: entry[3], reverse=True)


def _open_history_entry(kind: str, org_id: str, reports_root: Path | None, bulk_root: Path | None) -> None:
    if kind == "quick":
        bundle = service.report_store.load_saved_report(org_id, root=reports_root)
        if bundle is None:
            st.sidebar.error("Не удалось открыть отчёт.")
            return
        st.session_state.report_bundle = bundle
        st.session_state.report_markdown = render_markdown(bundle)
        st.session_state.report_is_saved = True
        st.session_state.input_url = bundle.collection.org.url
        st.session_state.input_revision += 1
        st.session_state.error_message = None
        st.session_state.process_view = None
    else:
        report = bulk.load_bulk(org_id, root=bulk_root)
        if report is None:
            st.sidebar.error("Не удалось открыть отчёт.")
            return
        st.session_state.bulk_report = report
        st.session_state.bulk_error = None
        st.session_state.input_url = report.collection.org.url
    st.session_state.view = kind
    st.session_state.history_selected = (kind, org_id)
    st.rerun()


def _dismiss_delete() -> None:
    st.session_state.delete_pending = None


@st.dialog("Удалить анализ?", on_dismiss=_dismiss_delete)
def _confirm_delete(kind: str, org_id: str, title: str, root: Path) -> None:
    st.write(f"«{title}» будет удалён из истории вместе с результатами анализа.")
    cancel, confirm = st.columns(2)
    if cancel.button("Отмена", width="stretch"):
        _dismiss_delete()
        st.rerun()
    if confirm.button("Удалить", type="primary", width="stretch"):
        lock = _pipeline_lock()
        if not lock.acquire(blocking=False):
            st.warning("Дождитесь завершения текущего анализа и повторите удаление.")
            return
        try:
            (root / f"{org_id}.json").unlink(missing_ok=True)
        except OSError:
            st.error("Не удалось удалить анализ. Попробуйте ещё раз.")
            return
        finally:
            lock.release()
        if kind == "bulk" and org_id in (st.session_state.compare_ids or ()):
            st.session_state.compare_ids = None
        if st.session_state.history_selected == (kind, org_id):
            _reset_analysis()
        _dismiss_delete()
        st.rerun()


def _reset_analysis() -> None:
    st.session_state.history_selected = None
    st.session_state.input_url = ""
    st.session_state.input_revision += 1
    st.session_state.report_bundle = None
    st.session_state.report_markdown = None
    st.session_state.process_view = None
    st.session_state.error_message = None
    st.session_state.bulk_report = None
    st.session_state.bulk_error = None


def _render_sidebar(reports_root: Path | None, bulk_root: Path | None) -> None:
    entries = _saved_entries(reports_root, bulk_root)
    with st.sidebar:
        st.html(SIDEBAR_HTML)
        for view, label in (("quick", "Быстрый анализ"), ("bulk", "Большой массив"), ("compare", "Сравнение")):
            if st.button(label, key=f"nav_{view}", type="primary" if st.session_state.view == view else "secondary", width="stretch"):
                st.session_state.view = view
                if view in ("quick", "bulk"):
                    _reset_analysis()
                st.rerun()
        st.html('<div class="ri-history-label">История отчётов</div>')
        if not entries:
            st.caption("Здесь появятся ваши сохранённые анализы.")
        for kind, org_id, title, _ in entries:
            kind_label = "Быстрый анализ" if kind == "quick" else "Большой массив"
            with st.container(key=f"history_row_{kind}_{org_id}"):
                entry, actions = st.columns([1, 0.19], gap=None, vertical_alignment="center")
                if entry.button(title if kind == "quick" else f"{title} · полностью",
                                key=f"history_{kind}_{org_id}", help=f"{title} · {kind_label}",
                                type="primary" if st.session_state.history_selected == (kind, org_id) else "secondary",
                                width="stretch"):
                    _open_history_entry(kind, org_id, reports_root, bulk_root)
                root = reports_root if kind == "quick" else bulk_root
                if root is not None and actions.button("Удалить", key=f"delete_{kind}_{org_id}",
                                                       icon=":material/delete_outline:",
                                                       help=f"Удалить анализ «{title}»", width="stretch"):
                    st.session_state.delete_pending = (kind, org_id)
        if st.session_state.get("auth_user"):
            st.caption(f"Вы вошли как {st.session_state.auth_name}")
            if st.button("Выйти из аккаунта", key="logout", width="stretch"):
                for key in list(st.session_state):
                    del st.session_state[key]
                st.rerun()
    for kind, org_id, title, _ in entries:
        if st.session_state.delete_pending == (kind, org_id):
            root = reports_root if kind == "quick" else bulk_root
            if root is not None:
                _confirm_delete(kind, org_id, title, root)
            break
    else:
        _dismiss_delete()


def _render_theme_group(title: str, themes, reviews_by_id, source_kind: str) -> None:
    st.subheader(title)
    if not themes:
        st.caption("Нет подтверждённых тем.")
        return

    for theme in sorted(themes, key=lambda item: len(set(item.supporting_review_ids)), reverse=True):
        safe_title = re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", theme.title)
        count = len(set(theme.supporting_review_ids))
        with st.expander(f"{safe_title} · {count}"):
            st.markdown(text_html(theme.explanation), unsafe_allow_html=True)
            st.caption(f"Тему подтверждают {count} отзывов.")
            for evidence in theme.evidence:
                st.markdown(text_html(evidence.quote, css_class="ri-quote"), unsafe_allow_html=True)
                review = reviews_by_id[evidence.review_id]
                source_url = (
                    _checked_source_url(review, "", source_kind)
                    if source_kind == "csv" else normalize_org_url(review.source_url).url
                )
                st.markdown(f"[Открыть источник](<{source_url}>)")


def _render_report(bundle, markdown: str, *, saved: bool = False, download_key: str = "download_report") -> None:
    collection = bundle.collection
    checked_org = collection.org
    collected_at = collection.collected_at
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        collected_at = collected_at.replace(tzinfo=timezone.utc)
    collected = collected_at.astimezone(_MOSCOW).strftime("%d.%m.%Y %H:%M МСК")

    st.title(_safe_markdown(collection.org_name or "Анализ отзывов"))
    prefix = "Сохранённый отчёт · " if saved else ""
    st.caption(f"{prefix}Сбор отзывов {collected}")
    with st.container(key=f"{download_key}_metrics"):
        analyzed, collected_count, rating = st.columns(3)
        analyzed.metric("В анализе", len(bundle.analyzed_reviews))
        collected_count.metric("В выборке", len(collection.reviews))
        rating.metric("Оценка на Картах", f"{collection.source_rating:g} из 5" if collection.source_rating is not None else "—")

    known_dates = [review.published_at for review in bundle.analyzed_reviews if review.published_at]
    if known_dates:
        dates = [
            (
                value.replace(tzinfo=timezone.utc)
                if value.tzinfo is None or value.utcoffset() is None
                else value
            )
            .astimezone(_MOSCOW)
            .date()
            for value in known_dates
        ]
        period = f"{min(dates):%d.%m.%Y} — {max(dates):%d.%m.%Y}"
    else:
        period = "неизвестен"
    if collection.stop_reason in {"deadline", "blocked", "rate_limited", "load_error", "layout_changed"}:
        st.warning("Загрузка остановилась раньше времени. Отчёт основан на доступной части отзывов.")

    overview, recommendations, details = st.tabs(["Обзор", "Рекомендации", "Данные отчёта"])
    with overview:
        st.subheader("Кратко")
        st.markdown(text_html(bundle.draft.summary, css_class="ri-copy ri-summary"), unsafe_allow_html=True)
        reviews_by_id = {review.review_id: review for review in bundle.analyzed_reviews}
        themes = bundle.draft.themes
        positive, negative = st.columns(2, gap="medium")
        with positive:
            _render_theme_group("Что хвалят", [item for item in themes if item.kind == "strength" and item.scope == "place"],
                                reviews_by_id, checked_org.source)
        with negative:
            _render_theme_group("На что жалуются", [item for item in themes if item.kind == "problem" and item.scope == "place"],
                                reviews_by_id, checked_org.source)
        for scope, label in (("network_or_other", "Отзывы о сети и других филиалах"),
                             ("unclear", "Отзывы без ясной привязки к филиалу")):
            group = [item for item in themes if item.scope == scope]
            if group:
                _render_theme_group(label, group, reviews_by_id, checked_org.source)

    with recommendations:
        if bundle.draft.actions:
            st.subheader("Что улучшить")
            for action in bundle.draft.actions:
                st.markdown(text_html(action.title, css_class="ri-action"), unsafe_allow_html=True)
                st.markdown(text_html(action.next_step), unsafe_allow_html=True)
        if bundle.draft.marketing_hypotheses:
            st.subheader("Что проверить")
            for hypothesis in bundle.draft.marketing_hypotheses:
                st.markdown(text_html(hypothesis.hypothesis, css_class="ri-action"), unsafe_allow_html=True)
                st.markdown(text_html(hypothesis.experiment), unsafe_allow_html=True)
                st.markdown(text_html(f"Показатель: {hypothesis.metric}"), unsafe_allow_html=True)
        if not (bundle.draft.actions or bundle.draft.marketing_hypotheses):
            st.caption("В этом отчёте нет рекомендаций.")

    with details:
        st.link_button("Открыть карточку организации", checked_org.url)
        st.write(f"Период отзывов: {period}")
        if collection.source_review_count is not None:
            st.write(f"Отзывов на карточке: {collection.source_review_count}")
        if collection.source_rating_count is not None:
            st.write(f"Оценок на карточке: {collection.source_rating_count}")
        st.caption(f"{bundle.model_name} · {bundle.analysis_seconds:.0f} с")
        quotes = sum(len(theme.evidence) for theme in bundle.draft.themes)
        st.write(f"Сверено с исходными отзывами: {quotes} цитат.")
        if bundle.warnings:
            st.subheader("Ограничения выборки")
            for warning in bundle.warnings:
                st.markdown(text_html(warning), unsafe_allow_html=True)
        if bundle.draft.excluded_reviews:
            with st.expander(f"Исключённые отзывы · {len(bundle.draft.excluded_reviews)}"):
                for excluded in bundle.draft.excluded_reviews:
                    reason = {"off_topic": "не по теме", "uninterpretable": "смысл неясен"}[excluded.reason]
                    st.text(f"{excluded.review_id} — {reason}")
        st.download_button(
            "Скачать отчёт",
            data=markdown.encode("utf-8"),
            file_name=f"report-{checked_org.org_id}.md",
            mime="text/markdown; charset=utf-8",
            key=download_key,
            on_click="ignore",
        )


def _render_quick_view(reports_root: Path | None) -> None:
    if st.session_state.report_bundle is not None:
        _render_report(st.session_state.report_bundle, st.session_state.report_markdown,
                       saved=st.session_state.report_is_saved)
        return

    with st.container(key="quick_start"):
        st.title("Что будем анализировать?")
        with st.form("analysis_form"):
            link, action = st.columns([1, 0.33], gap="small", vertical_alignment="center")
            submitted_url = link.text_input(
                "Ссылка на организацию в Яндекс Картах", value=st.session_state.input_url,
                key=f"input_url_{st.session_state.input_revision}",
                placeholder="Ссылка на Яндекс Карты", label_visibility="collapsed",
            )
            submitted = action.form_submit_button("Проанализировать", key="analyze_submit", type="primary", width="stretch")

    if submitted:
        st.session_state.input_url = submitted_url

    process_slot = st.empty()
    preview_slot = st.empty()

    def draw_process() -> None:
        view = st.session_state.process_view
        if view is not None:
            with process_slot.container():
                components.html(render_process(view), height=(290 if view.stage == 2 else 240) if not view.cached else 65)

    def update_progress(label: str) -> None:
        st.session_state.process_view.update(label)
        draw_process()

    def update_preview(collection) -> None:
        preview_slot.markdown(render_preview(collection), unsafe_allow_html=True)

    def update_insight(event: AnalysisPreview) -> None:
        preview_slot.markdown(render_analysis_preview(event), unsafe_allow_html=True)

    draw_process()

    if submitted:
        st.session_state.report_bundle = None
        st.session_state.report_markdown = None
        st.session_state.report_is_saved = False
        st.session_state.error_message = None
        st.session_state.process_view = None
        process_slot.empty()
        try:
            normalize_org_url(st.session_state.input_url)
        except UrlError as error:
            st.session_state.error_message = str(error)
        else:
            lock = _pipeline_lock()
            if not lock.acquire(blocking=False):
                st.session_state.error_message = "Сейчас уже выполняется анализ. Дождитесь завершения."
            else:
                try:
                    st.session_state.process_view = ProcessView()
                    draw_process()
                    bundle, from_cache = service.get_report(
                        st.session_state.input_url,
                        refresh=False,
                        progress=update_progress,
                        preview=update_preview,
                        insight=update_insight,
                        **({"root": reports_root} if reports_root is not None else {}),
                    )
                    markdown = render_markdown(bundle)
                    st.session_state.report_bundle = bundle
                    st.session_state.report_markdown = markdown
                    st.session_state.report_is_saved = from_cache
                    st.session_state.history_selected = ("quick", bundle.collection.org.org_id)
                    st.session_state.process_view.complete(cached=from_cache)
                except (
                    UrlError,
                    CollectionError,
                    EvidenceValidationError,
                    ModelAccessError,
                    ModelTimeoutError,
                    ModelResponseError,
                ) as error:
                    if isinstance(error, (ModelAccessError, ModelTimeoutError, ModelResponseError)):
                        _save_safe_diagnostic(error)
                    st.session_state.error_message = _error_message(error)
                except Exception as error:
                    saved = _save_safe_diagnostic(error)
                    st.session_state.error_message = (
                        "Не удалось завершить анализ. Диагностика сохранена локально."
                        if saved
                        else "Не удалось завершить анализ, и диагностику не удалось сохранить."
                    )
                finally:
                    lock.release()
                    if st.session_state.error_message:
                        st.session_state.process_view.fail()
                    draw_process()
                    preview_slot.empty()

    if submitted and st.session_state.report_bundle is not None:
        st.rerun()

    if st.session_state.error_message:
        st.error(st.session_state.error_message)


def _render_bulk_view(bulk_root: Path | None) -> None:
    report = st.session_state.bulk_report
    if report is None:
        with st.container(key="bulk_start"):
            st.title("Большой массив отзывов")
            st.caption("До 1000 отзывов. Прогресс сохраняется после каждой части.")
            with st.form("bulk_form"):
                link, action = st.columns([1, 0.33], gap="small", vertical_alignment="center")
                bulk_url = link.text_input(
                    "Ссылка на организацию для полного анализа", value=st.session_state.input_url,
                    placeholder="Ссылка на Яндекс Карты", label_visibility="collapsed",
                )
                start_bulk = action.form_submit_button("Проанализировать", type="primary", width="stretch")
    else:
        bulk_url = report.collection.org.url
        start_bulk = not report.complete and st.button("Продолжить анализ", type="primary")
    if start_bulk:
        st.session_state.input_url = bulk_url
        st.session_state.bulk_error = None
        st.session_state.bulk_report = None
        lock = _pipeline_lock()
        if not lock.acquire(blocking=False):
            st.session_state.bulk_error = "Сейчас уже выполняется анализ. Дождитесь завершения."
        else:
            try:
                with st.status("Собираем и анализируем отзывы", expanded=True) as status:
                    result = bulk.run_bulk(
                        bulk_url, refresh=False,
                        progress=lambda message: st.write(message),
                        root=bulk_root,
                    )
                    st.session_state.bulk_report = result
                    st.session_state.history_selected = ("bulk", result.collection.org.org_id)
                    status.update(label="Полный анализ завершён", state="complete")
            except (UrlError, CollectionError, ModelAccessError, ModelTimeoutError,
                    ModelResponseError, EvidenceValidationError, ValueError) as error:
                st.session_state.bulk_error = _error_message(error) if not isinstance(error, ValueError) else str(error)
                try:
                    st.session_state.bulk_report = bulk.load_bulk(normalize_org_url(bulk_url).org_id, root=bulk_root)
                except UrlError:
                    pass
            except Exception as error:
                _save_safe_diagnostic(error)
                st.session_state.bulk_error = "Не удалось завершить полный анализ. Сохранённые части можно продолжить позже."
                try:
                    st.session_state.bulk_report = bulk.load_bulk(normalize_org_url(bulk_url).org_id, root=bulk_root)
                except UrlError:
                    pass
            finally:
                lock.release()
    if start_bulk and st.session_state.bulk_report is not None:
        st.session_state.history_selected = ("bulk", st.session_state.bulk_report.collection.org.org_id)
        st.rerun()
    if st.session_state.bulk_error:
        st.error(st.session_state.bulk_error)
    if st.session_state.bulk_report is not None:
        report = st.session_state.bulk_report
        analyzed = sum(len(batch.reviews) for batch in report.batches)
        st.caption(f"Полный анализ · обработано {analyzed} из {len(report.collection.reviews)} отзывов")
        if report.skipped_review_ids:
            st.warning(f"Не вошли в порции из-за размера текста: {len(report.skipped_review_ids)} отзывов.")
        if report.batches:
            batch_index = st.selectbox("Часть отчёта", range(len(report.batches)),
                                       format_func=lambda value: f"Часть {value + 1} · {len(report.batches[value].reviews)} отзывов")
            chosen = bulk.batch_bundle(report, batch_index)
            _render_report(chosen, render_markdown(chosen), download_key="download_bulk_batch")
            st.download_button("Скачать полный отчёт", bulk.render_bulk_markdown(report),
                               file_name=f"bulk-{report.collection.org.org_id}.md",
                               mime="text/markdown; charset=utf-8")
            _render_trends(report)
        else:
            st.title(_safe_markdown(report.collection.org_name or "Большой массив отзывов"))



def _render_compare_view(bulk_root: Path | None) -> None:
    st.title("Сравнение организаций")
    st.caption("Выберите два сохранённых полных анализа. Для каждого покажем охват, оценки и подтверждённые темы.")
    entries = _saved_entries(None, bulk_root)
    if len(entries) < 2:
        st.info("Для сравнения сначала создайте полные анализы двух организаций в разделе «Большой массив».")
        return
    labels = {org_id: f"{title} · {org_id}" for _, org_id, title, _ in entries}
    ids = list(labels)
    with st.form("compare_form"):
        first_id = st.selectbox("Первая организация", ids, format_func=lambda value: labels[value])
        second_id = st.selectbox("Вторая организация", ids, index=1, format_func=lambda value: labels[value])
        compare = st.form_submit_button("Сравнить", type="primary", width="stretch")
    if compare:
        st.session_state.compare_ids = (first_id, second_id)
    selected = st.session_state.compare_ids
    if selected is None:
        return
    if selected[0] == selected[1]:
        st.warning("Выберите две разные организации.")
        return
    reports = [bulk.load_bulk(org_id, root=bulk_root) for org_id in selected]
    if any(item is None or not item.batches for item in reports):
        st.warning("Один из отчётов недоступен или ещё не содержит проанализированных частей.")
        return
    rows = []
    for item in reports:
        analyzed_reviews = [review for batch in item.batches for review in batch.reviews]
        ratings = [review.rating for review in analyzed_reviews if review.rating is not None]
        rows.append({
            "Организация": item.collection.org_name,
            "Собрано": len(item.collection.reviews),
            "Проанализировано": len(analyzed_reviews),
            "Средняя оценка выборки": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "Тем о сильных сторонах": sum(theme.kind == "strength" for batch in item.batches for theme in batch.draft.themes),
            "Тем о проблемах": sum(theme.kind == "problem" for batch in item.batches for theme in batch.draft.themes),
        })
    st.dataframe(rows, hide_index=True, width="stretch")
    for item in reports:
        st.markdown(f"**{item.collection.org_name}: темы по частям**")
        st.write("; ".join(theme.title for batch in item.batches for theme in batch.draft.themes))
    st.caption("Названия тем могут различаться между частями. Сравнение показывает отчёты рядом без автоматического отождествления тем.")



def main() -> None:
    configure_llm()
    st.set_page_config(page_title="Что говорят об организации", page_icon="💬", layout="wide")
    _state_defaults()
    st.html(APP_CSS)
    if not _auth_gate():
        return
    user_id = st.session_state.get("auth_user")
    reports_root = auth.reports_dir(user_id) if user_id else None
    bulk_root = auth.bulk_dir(user_id) if user_id else None
    _render_sidebar(reports_root, bulk_root)
    view = st.session_state.view
    if view == "bulk":
        _render_bulk_view(bulk_root)
    elif view == "compare":
        _render_compare_view(bulk_root)
    else:
        _render_quick_view(reports_root)

def _render_trends(report) -> None:
    """Count dated supporting reviews by month; unknown dates stay out of chart."""
    from collections import Counter
    rows = Counter()
    for batch in report.batches:
        by_id = {review.review_id: review for review in batch.reviews}
        for theme in batch.draft.themes:
            for review_id in set(theme.supporting_review_ids):
                date = by_id[review_id].published_at
                if date is not None:
                    rows[(date.strftime("%Y-%m"), theme.title)] += 1
    st.subheader("Темы во времени")
    if rows:
        import pandas as pd
        totals = Counter()
        for (_, title), count in rows.items():
            totals[title] += count
        top_titles = [title for title, _ in totals.most_common(5)]
        months = sorted({month for month, _ in rows})
        chart = pd.DataFrame(
            {title: [rows.get((month, title), 0) for month in months] for title in top_titles},
            index=months,
        )
        st.line_chart(chart, x_label="Месяц", y_label="Подтверждающих отзывов")
        st.dataframe([{"Месяц": month, "Тема": title, "Отзывов": count}
                      for (month, title), count in sorted(rows.items())], hide_index=True)
    else:
        st.caption("У подтверждающих отзывов нет дат публикации.")
    st.caption("Показано число отзывов с датой публикации. Одинаковые названия тем объединены; разные формулировки остаются отдельно.")


if __name__ == "__main__":
    main()
