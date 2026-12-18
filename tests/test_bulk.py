from datetime import datetime, timezone

import pytest

from review_insights import auth, bulk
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
