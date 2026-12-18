"""Serve the React workspace and its same-origin API."""

import argparse
import asyncio
import json
import logging
import re
import secrets
from collections import Counter, OrderedDict
from functools import lru_cache
from pathlib import Path
from time import time

from tornado.web import Application, HTTPError, RequestHandler, StaticFileHandler

from review_insights import auth, bulk, report_store, service
from review_insights.models import (
    CollectionError, EvidenceValidationError, ModelAccessError, ModelResponseError,
    ModelTimeoutError, UrlError,
)
from review_insights.reporting import render_markdown
from review_insights.urls import MAX_ORG_URL_CHARS, normalize_org_url

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
SESSION_COOKIE = "review_session"
SESSION_DAYS = 1


class ApiError(HTTPError):
    def __init__(self, status, message):
        super().__init__(status)
        self.message = message


def directory(kind, user_id):
    return auth.reports_dir(user_id) if kind == "quick" else auth.bulk_dir(user_id)


def load_report(kind, user_id, org_id):
    loader = report_store.load_saved_report if kind == "quick" else bulk.load_bulk
    return loader(org_id, root=directory(kind, user_id))


@lru_cache(maxsize=512)
def history_name(kind, user_id, org_id, modified_ns):
    report = load_report(kind, user_id, org_id)
    return (report.collection.org_name, kind == "quick" or report.complete) if report else None


def history(user_id):
    items = []
    for kind in ("quick", "bulk"):
        for path in directory(kind, user_id).glob("*.json"):
            if not re.fullmatch(r"[0-9]{1,20}", path.stem) or path.is_symlink():
                continue
            try:
                modified = path.stat().st_mtime_ns
            except OSError:
                continue
            details = history_name(kind, user_id, path.stem, modified)
            if details is not None:
                title, complete = details
                items.append(dict(kind=kind, id=path.stem, title=title, complete=complete, modified=modified))
    return sorted(items, key=lambda item: item["modified"], reverse=True)


def report_payload(report, kind):
    collection = report.collection
    if kind == "quick":
        batches = [(report.draft, report.analyzed_reviews, report.analysis_seconds)]
        warnings = report.warnings
    else:
        batches = [(part.draft, part.reviews, part.analysis_seconds) for part in report.batches]
        warnings = collection.warnings
    result_parts = []
    trends = Counter()
    ratings = []
    for draft, reviews, seconds in batches:
        part = draft.model_dump(mode="json")
        index = {item.review_id: item for item in reviews}
        ratings.extend(item.rating for item in reviews if item.rating is not None)
        for theme in part["themes"]:
            for citation in theme["evidence"]:
                review = index[citation["review_id"]]
                citation.update(date=review.date_label, rating=review.rating)
            if theme["scope"] != "place":
                continue
            for source_id in set(theme["supporting_review_ids"]):
                published = index[source_id].published_at
                if published:
                    trends[(published.strftime("%Y-%m"), theme["title"])] += 1
        part.update(count=len(reviews), seconds=round(seconds))
        result_parts.append(part)
    dates = sorted(review.published_at.date().isoformat()
                   for _, reviews, _ in batches for review in reviews if review.published_at)
    return dict(
        title=collection.org_name, url=collection.org.url, id=collection.org.org_id, kind=kind,
        address=collection.org_address, category=collection.org_category,
        collected_at=collection.collected_at.isoformat(), collected=len(collection.reviews),
        analyzed=sum(part["count"] for part in result_parts), rating=collection.source_rating,
        source_review_count=collection.source_review_count, source_rating_count=collection.source_rating_count,
        average_rating=round(sum(ratings) / len(ratings), 2) if ratings else None,
        warnings=warnings, stop_reason=collection.stop_reason, model=report.model_name,
        complete=kind == "quick" or report.complete, parts=result_parts,
        period=[dates[0], dates[-1]] if dates else None,
        trends=[dict(month=month, title=title, count=count)
                for (month, title), count in sorted(trends.items())] if kind == "bulk" else [],
    )


class AnalysisJobs:
    def __init__(self):
        self.active = None
        self.recent = OrderedDict()

    def start(self, user_id, kind, url):
        if self.active is not None:
            raise ApiError(409, "Сейчас уже выполняется анализ. Попробуйте чуть позже.")
        org = normalize_org_url(url)
        job = dict(kind=kind, id=org.org_id, url=org.url, state="working", started=time(),
                   stage="collect", progress="Подключаемся к Яндекс Картам…")
        self.active = (user_id, kind, org.org_id)
        self.recent[user_id] = job
        self.recent.move_to_end(user_id)
        while len(self.recent) > 100:
            self.recent.popitem(last=False)
        asyncio.create_task(self.run(user_id, job))
        return job

    async def run(self, user_id, job):
        loop = asyncio.get_running_loop()
        stage = "collect"
        last_batch = job["kind"] == "quick"

        def progress(message):
            nonlocal stage, last_batch
            batch = re.match(r"Анализируем часть (\d+) из (\d+)", message)
            if batch:
                last_batch = batch[1] == batch[2]
            if message.startswith("Анализируем") and stage == "collect":
                stage = "analyze"
            elif last_batch and message.startswith(("Проверяем", "Модель исправляет")):
                stage = "verify"
            loop.call_soon_threadsafe(job.update, {"stage": stage, "progress": message})

        try:
            root = directory(job["kind"], user_id)
            if job["kind"] == "quick":
                await asyncio.to_thread(service.get_report, job["url"], progress=progress, root=root, quick=True)
            else:
                await asyncio.to_thread(bulk.run_bulk, job["url"], progress=progress, root=root)
            if stage == "collect":
                job.update(state="done", stage="cached", progress="Готовый отчёт открыт.")
            else:
                job.update(state="done", stage="verify", progress="Отчёт сохранён.")
        except (CollectionError, ModelAccessError, ModelResponseError, UrlError) as error:
            job.update(state="failed", progress=str(error))
        except ModelTimeoutError:
            job.update(state="failed", progress="Анализ занял слишком много времени. Попробуйте ещё раз.")
        except EvidenceValidationError:
            job.update(state="failed", progress="Не удалось подтвердить выводы цитатами из отзывов.")
        except Exception:
            logging.error("Analysis failed", exc_info=True)
            job.update(state="failed", progress="Не удалось завершить анализ.")
        finally:
            self.active = None


class Api(RequestHandler):
    def set_default_headers(self):
        self.set_header("Cache-Control", "no-store")
        self.set_header("X-Content-Type-Options", "nosniff")

    def write_error(self, status_code, **kwargs):
        error = kwargs.get("exc_info", (None, None))[1]
        message = error.message if isinstance(error, ApiError) else None
        self.finish({"error": message or "Запрос не выполнен."})

    def session(self):
        value = self.get_secure_cookie(SESSION_COOKIE, max_age_days=SESSION_DAYS)
        return json.loads(value) if value else None

    def user_id(self):
        session = self.session()
        if not session:
            raise ApiError(401, "Войдите в аккаунт.")
        return session["id"]

    def body_json(self):
        if self.request.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise ApiError(415, "Ожидается JSON.")
        if self.request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            raise ApiError(403, "Запрос с другого сайта отклонён.")
        try:
            value = json.loads(self.request.body)
        except (ValueError, UnicodeError) as error:
            raise ApiError(400, "Некорректный запрос.") from error
        if not isinstance(value, dict) or any(
            not isinstance(item, str) or len(item) > (MAX_ORG_URL_CHARS if key == "url" else 2048)
            for key, item in value.items()
        ):
            raise ApiError(400, "Некорректные поля запроса.")
        return value

    async def get(self, action, kind=None, org_id=None, download=None):
        if action == "session":
            session = self.session()
            self.finish({"user": session["name"] if session else None})
            return
        user_id = self.user_id()
        if action == "history":
            self.finish({"items": await asyncio.to_thread(history, user_id)})
        elif action == "analysis":
            self.finish({"job": self.settings["jobs"].recent.get(user_id)})
        elif action == "reports":
            report = await asyncio.to_thread(load_report, kind, user_id, org_id)
            if report is None:
                raise ApiError(404, "Отчёт не найден.")
            if download:
                render = render_markdown if kind == "quick" else bulk.render_bulk_markdown
                self.set_header("Content-Type", "text/markdown; charset=utf-8")
                self.set_header("Content-Disposition", f'attachment; filename="report-{org_id}-{kind}.md"')
                self.finish(await asyncio.to_thread(render, report))
            else:
                self.finish(await asyncio.to_thread(report_payload, report, kind))
        else:
            raise HTTPError(404)

    async def post(self, action, kind=None, org_id=None, download=None):
        data = self.body_json()
        if action in ("login", "register"):
            name, password = data.get("username", "").strip().lower(), data.get("password", "")
            try:
                if action == "register":
                    user_id = await asyncio.to_thread(auth.register, name, password)
                else:
                    user_id = await asyncio.to_thread(auth.login, name, password)
            except ValueError as error:
                raise ApiError(400, str(error)) from error
            if not user_id:
                raise ApiError(401, "Неверный логин или пароль.")
            local = self.request.host.split(":")[0] in ("localhost", "127.0.0.1")
            self.set_secure_cookie(SESSION_COOKIE, json.dumps({"id": user_id, "name": name}),
                                   httponly=True, samesite="Strict", secure=not local or self.request.protocol == "https",
                                   expires_days=SESSION_DAYS)
            self.finish({"user": name})
        elif action == "logout":
            self.clear_cookie(SESSION_COOKIE)
            self.finish({})
        elif action == "analysis":
            user_id = self.user_id()
            kind = data.get("kind")
            if kind not in ("quick", "bulk"):
                raise ApiError(400, "Выберите режим анализа.")
            try:
                job = self.settings["jobs"].start(user_id, kind, data.get("url", ""))
            except UrlError as error:
                raise ApiError(400, str(error)) from error
            self.set_status(202)
            self.finish({"job": job})
        elif action == "reports" and download == "delete":
            user_id = self.user_id()
            if self.settings["jobs"].active == (user_id, kind, org_id):
                raise ApiError(409, "Дождитесь завершения анализа.")
            (directory(kind, user_id) / f"{org_id}.json").unlink(missing_ok=True)
            self.finish({})
        else:
            raise HTTPError(404)


class Health(RequestHandler):
    def get(self):
        self.finish("ok")


def create_app():
    return Application([
        (r"/api/(session|login|register|logout|history|analysis)", Api),
        (r"/api/(reports)/(quick|bulk)/([0-9]{1,20})(?:/(download|delete))?", Api),
        (r"/_stcore/health", Health),
        (r"/(.*)", StaticFileHandler, dict(path=str(DIST), default_filename="index.html")),
    ], cookie_secret=secrets.token_urlsafe(48), jobs=AnalysisJobs())


async def serve(port, address):
    if not (DIST / "index.html").is_file():
        raise SystemExit("Сначала соберите интерфейс: npm ci && npm run build (в каталоге frontend).")
    create_app().listen(port, address=address, max_body_size=16_384, xheaders=True)
    print(f"Review Insights: http://{address}:{port}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8502)
    parser.add_argument("--address", default="127.0.0.1")
    args = parser.parse_args()
    asyncio.run(serve(args.port, args.address))
