from datetime import datetime, timezone

import pytest

from review_insights import auth, bulk, imports
from review_insights.reporting import render_markdown
from streamlit.testing.v1 import AppTest
from pathlib import Path
from review_insights.models import BatchResult, CollectionResult, EvidenceValidationError, ExcludedReview, OrgRef, ReportDraft, Review


ORG_URL = "https://yandex.ru/maps/org/a/123/reviews/"


def collection_of(count):
    reviews = [Review(
        review_id=f"r{index}", text=f"Отзыв {index}", rating=4,
        published_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        date_label="1 октября", source_url=ORG_URL,
    ) for index in range(count)]
    return CollectionResult(
        org=OrgRef(org_id="123", url=ORG_URL), org_name="Кафе",
        collected_at=datetime.now(timezone.utc), source_review_count=count,
        source_rating_count=count, source_rating=4, reviews=reviews,
        stop_reason="exhausted", sort_mode="newest", warnings=[],
    )


def excluded_draft(reviews):
    return ReportDraft(
        summary="Все отзывы без подробностей.", themes=[], actions=[],
        marketing_hypotheses=[], excluded_reviews=[
            ExcludedReview(review_id=item.review_id, reason="uninterpretable") for item in reviews
        ],
    )


def test_bulk_processes_all_reviews_and_resumes_after_failed_batch(monkeypatch, tmp_path):
    source = collection_of(125)
    calls = []
    monkeypatch.setattr(bulk, "run_collection", lambda org, **kwargs: source)

    def failing_model(collection, reviews, *, progress=None, model_name=None):
        assert model_name == bulk.DEFAULT_MODEL
        calls.append([item.review_id for item in reviews])
        if len(calls) == 2:
            raise RuntimeError("temporary failure")
        return excluded_draft(reviews)

    monkeypatch.setattr(bulk, "analyze_reviews", failing_model)
    with pytest.raises(RuntimeError):
        bulk.run_bulk(ORG_URL, root=tmp_path)
    partial = bulk.load_bulk("123", root=tmp_path)
    assert partial is not None and not partial.complete
    assert len(partial.batches) == 1
    partial.model_name = "gpt-6.1-sol"
    bulk.save_bulk(partial, root=tmp_path)

    monkeypatch.setattr(bulk, "run_collection", lambda *args, **kwargs: pytest.fail("recollected"))
    def resumed_model(collection, reviews, *, progress=None, model_name=None):
        assert model_name == "gpt-6.1-sol"
        return excluded_draft(reviews)

    monkeypatch.setattr(bulk, "analyze_reviews", resumed_model)
    result = bulk.run_bulk(ORG_URL, root=tmp_path)
    assert result.complete and len(result.batches) == 3
    assert sum(len(batch.reviews) for batch in result.batches) == 125
    assert bulk.load_bulk("123", root=tmp_path) == result


def test_bulk_rejects_mismatched_review_evidence(tmp_path):
    collection = collection_of(1)
    report = bulk.BulkReport(
        collection=collection, batches=[BatchResult(
            reviews=collection.reviews,
            draft=excluded_draft([Review(
                review_id="fake", text="Ложный отзыв", rating=5,
                published_at=None, date_label="", source_url=ORG_URL,
            )]), analysis_seconds=1,
        )], skipped_review_ids=[], analysis_started_at=datetime.now(timezone.utc),
        model_name="test", complete=True,
    )
    with pytest.raises(EvidenceValidationError):
        bulk.save_bulk(report, root=tmp_path)


def test_local_accounts_separate_report_directories(monkeypatch, tmp_path):
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path))
    first = auth.register("owner-one", "long password one")
    second = auth.register("owner-two", "long password two")
    assert auth.login("owner-one", "long password one") == first
    assert auth.login("owner-one", "wrong password") is None
    assert auth.reports_dir(first) != auth.reports_dir(second)
    assert auth.bulk_dir(first) != auth.bulk_dir(second)
    with pytest.raises(ValueError):
        auth.register("owner-one", "another password")


def test_csv_import_from_another_platform_is_labeled_and_checked(monkeypatch, tmp_path):
    raw = (
        "text;rating;published_at;source_url\n"
        "Хороший сервис;5;2026-10-01;https://2gis.ru/moscow/firm/123\n"
        "Долго ждал;2;2026-10-02;https://2gis.ru/moscow/firm/123\n"
    ).encode("utf-8")
    source = "https://2gis.ru/moscow/firm/123"
    collection = imports.parse_reviews_csv(raw, "Тестовая компания", source)
    assert collection.org.source == "csv"
    assert len(collection.reviews) == 2
    assert collection.reviews[0].rating == 5
    monkeypatch.setattr(bulk, "analyze_reviews", lambda collected, reviews, *, progress=None, model_name=None: excluded_draft(reviews))
    report = imports.analyze_import(raw, "Тестовая компания", source, root=tmp_path)
    assert report.complete
    assert "https://2gis.ru" in render_markdown(bulk.batch_bundle(report, 0))
    assert imports.analyze_import(raw, "Тестовая компания", source, root=tmp_path) == report
    with pytest.raises(EvidenceValidationError):
        imports.parse_reviews_csv(b"text\nhello\n", "Тест", "http://localhost/private")


def test_bulk_screen_renders_chart_and_batch_report(monkeypatch, collection, valid_draft):
    monkeypatch.setenv("APP_AUTH_REQUIRED", "0")
    report = bulk.BulkReport(
        collection=collection, batches=[BatchResult(
            reviews=bulk.ordered_reviews(collection.reviews), draft=valid_draft, analysis_seconds=1,
        )], skipped_review_ids=[], analysis_started_at=datetime.now(timezone.utc),
        model_name="test", complete=True,
    )
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
    app.session_state.bulk_report = report
    app.session_state.view = "bulk"
    app.run(timeout=15)
    assert not app.exception
    assert any("Темы во времени" in item.value for item in app.subheader)


def test_saved_bulk_opens_from_history_without_collecting_or_calling_model(monkeypatch, tmp_path, collection, valid_draft):
    monkeypatch.setenv("APP_AUTH_REQUIRED", "0")
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path))
    report = bulk.BulkReport(
        collection=collection, batches=[BatchResult(
            reviews=bulk.ordered_reviews(collection.reviews), draft=valid_draft, analysis_seconds=1,
        )], skipped_review_ids=[], analysis_started_at=datetime.now(timezone.utc),
        model_name="test", complete=True,
    )
    user_id = auth.register("bulk-history-user", "secure password 123")
    bulk.save_bulk(report, root=auth.bulk_dir(user_id))
    monkeypatch.setattr(bulk, "run_bulk", lambda *args, **kwargs: pytest.fail("live analysis started"))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"))
    app.session_state.auth_user = user_id
    app.session_state.auth_name = "bulk-history-user"
    app.run()
    next(button for button in app.button if button.key == f"history_bulk_{report.collection.org.org_id}").click()
    app.run(timeout=15)
    assert not app.exception
    assert app.session_state.bulk_report == report


def test_compare_uses_two_saved_full_reports(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_AUTH_REQUIRED", "0")
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path))
    user_id = auth.register("compare-user", "secure password 123")
    for org_id, name in (("123", "Первое кафе"), ("456", "Второе кафе")):
        url = f"https://yandex.ru/maps/org/a/{org_id}/reviews/"
        collection = collection_of(2)
        collection.org = OrgRef(org_id=org_id, url=url)
        collection.org_name = name
        for review in collection.reviews:
            review.source_url = url
        report = bulk.BulkReport(
            collection=collection,
            batches=[BatchResult(reviews=collection.reviews, draft=excluded_draft(collection.reviews), analysis_seconds=1)],
            skipped_review_ids=[], analysis_started_at=datetime.now(timezone.utc),
            model_name="test", complete=True,
        )
        bulk.save_bulk(report, root=auth.bulk_dir(user_id))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"))
    app.session_state.auth_user = user_id
    app.session_state.auth_name = "compare-user"
    app.session_state.view = "compare"
    app.run()
    next(button for button in app.button if button.label == "Сравнить").click().run()
    assert not app.exception
    assert len(app.dataframe) == 1
    assert "Первое кафе" in str(app.dataframe[0].value)
    assert "Второе кафе" in str(app.dataframe[0].value)
