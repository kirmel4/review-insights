import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from tornado.testing import AsyncHTTPTestCase

from review_insights import auth, bulk, report_store, service, web
from review_insights.models import BatchResult, BulkReport


class Client(AsyncHTTPTestCase):
    def get_app(self):
        return web.create_app()

    def request(self, path, body=None, cookie=None):
        headers = {"Cookie": cookie} if cookie else {}
        if body is None:
            return self.fetch(path, headers=headers)
        headers["Content-Type"] = "application/json"
        return self.fetch(path, method="POST", headers=headers, body=json.dumps(body))

    def login(self, name):
        response = self.request("/api/login", {"username": name, "password": "sample password 123"})
        assert response.code == 200
        return response.headers["Set-Cookie"].split(";", 1)[0]


def test_comparison_history_marks_incomplete_and_trends_only_this_place(monkeypatch, tmp_path, collection, valid_draft):
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path))
    user_id = auth.register("comparison-owner", "sample password 123")
    draft = valid_draft.model_copy(deep=True)
    draft.themes[0].scope = "network_or_other"
    report = BulkReport(
        collection=collection, batches=[BatchResult(reviews=bulk.split_reviews(collection.reviews)[0][0], draft=draft, analysis_seconds=1)],
        skipped_review_ids=[], analysis_started_at=datetime.now(timezone.utc),
        model_name="test", complete=True,
    )
    bulk.save_bulk(report, root=auth.bulk_dir(user_id))
    web.history_name.cache_clear()
    assert web.history(user_id)[0]["complete"] is True
    assert web.report_payload(report, "bulk")["trends"] == []
    report.complete = False
    bulk.save_bulk(report, root=auth.bulk_dir(user_id))
    web.history_name.cache_clear()
    assert web.history(user_id)[0]["complete"] is False


def test_web_jobs_reports_and_deletion_use_the_signed_in_account(monkeypatch, tmp_path, valid_bundle):
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path))
    other_user = auth.register("two", "sample password 123")
    valid_bundle.collection.org_address = "Москва, ул. Лесная, 10"
    valid_bundle.collection.org_category = "Кафе"
    org = valid_bundle.collection.org

    def save(url, *, root, progress, quick):
        assert quick is True
        assert url == org.url
        progress("Проверяем цитаты")
        report_store.save_report(valid_bundle, root=root)
        return valid_bundle, False

    monkeypatch.setattr(service, "get_report", save)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(check_account_isolation, valid_bundle, other_user).result(timeout=15)


def check_account_isolation(valid_bundle, other_user):
    org = valid_bundle.collection.org
    client = Client()
    client.setUp()
    try:
        assert client.request("/api/history").code == 401
        registration = client.request("/api/register", {"username": "one", "password": "sample password 123"})
        assert registration.code == 200
        assert json.loads(registration.body)["user"] == "one"
        first, second = client.login("one"), client.login("two")
        long_url = org.url + "?display-text=%D0%93%D0%B4%D0%B5&sctx=" + "Z" * 2500
        assert client.request("/api/analysis", {"kind": "quick", "url": long_url}, first).code == 202
        for _ in range(50):
            job = json.loads(client.request("/api/analysis", cookie=first).body)["job"]
            if job["state"] != "working":
                break
            time.sleep(.01)
        assert job["state"] == "done"
        path = f"/api/reports/quick/{org.org_id}"
        report = client.request(path, cookie=first)
        assert report.code == 200
        data = json.loads(report.body)
        assert data["parts"][0]["summary"] == valid_bundle.draft.summary
        assert data["address"] == valid_bundle.collection.org_address
        assert data["category"] == valid_bundle.collection.org_category
        assert client.request(path, cookie=second).code == 404
        assert client.request(path + "/download", cookie=first).headers["Content-Disposition"].endswith('.md"')
        other_file = report_store.save_report(valid_bundle, root=auth.reports_dir(other_user))
        assert client.request(path + "/delete", {}, first).code == 200
        assert client.request(path, cookie=first).code == 404
        assert other_file.is_file()
    finally:
        client.tearDown()
