"""Resumable analysis of every collected review in bounded model requests."""

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Callable

from pydantic import ValidationError

from review_insights.config import (
    BULK_COLLECT_TIMEOUT_S, BULK_MAX_REVIEWS, DEFAULT_MODEL,
    MAX_ANALYSIS_REVIEWS, MAX_INPUT_CHARS,
)
from review_insights.llm import analyze_reviews
from review_insights.models import BatchResult, BulkReport, CollectionResult, EvidenceValidationError, ReportBundle, Review, UrlError
from review_insights.reporting import _checked_external_url, _checked_source_url, _safe_markdown, render_markdown, validate_evidence
from review_insights.selection import deduplicate_reviews
from review_insights.service import run_collection
from review_insights.urls import normalize_org_url


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAX_BULK_BYTES = 16 * 1024 * 1024


def _path(org_id: str, root: Path | None = None) -> Path:
    if not org_id.isascii() or not org_id.isdecimal() or not 1 <= len(org_id) <= 20:
        raise ValueError("Invalid organization ID")
    return (root or PROJECT_ROOT / "artifacts" / "bulk") / f"{org_id}.json"


def ordered_reviews(reviews: list[Review]) -> list[Review]:
    unique = deduplicate_reviews(reviews)
    dated = [item for item in unique if item.published_at is not None]
    undated = [item for item in unique if item.published_at is None]
    def timestamp(item: Review) -> datetime:
        value = item.published_at
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    dated.sort(key=timestamp, reverse=True)
    return dated + undated


def split_reviews(reviews: list[Review]) -> tuple[list[list[Review]], list[str]]:
    """Use each eligible review once, retaining source order within each chunk."""
    batches: list[list[Review]] = []
    skipped: list[str] = []
    current: list[Review] = []
    chars = 0
    for review in ordered_reviews(reviews):
        size = len(review.text)
        if size > MAX_INPUT_CHARS:
            skipped.append(review.review_id)
            continue
        if current and (len(current) == MAX_ANALYSIS_REVIEWS or chars + size > MAX_INPUT_CHARS):
            batches.append(current)
            current, chars = [], 0
        current.append(review)
        chars += size
    if current:
        batches.append(current)
    return batches, skipped


def validate_bulk(report: BulkReport) -> None:
    org_id = report.collection.org.org_id
    if report.collection.org.source == "yandex":
        if normalize_org_url(report.collection.org.url).org_id != org_id:
            raise ValueError("Collection organization mismatch")
    else:
        _checked_external_url(report.collection.org.url)
    for review in report.collection.reviews:
        _checked_source_url(review, org_id, report.collection.org.source)
    expected, skipped = split_reviews(report.collection.reviews)
    if report.skipped_review_ids != skipped or len(report.batches) > len(expected):
        raise ValueError("Bulk report selection mismatch")
    if report.complete and len(report.batches) != len(expected):
        raise ValueError("Incomplete bulk report")
    for batch, reviews in zip(report.batches, expected):
        if batch.reviews != reviews:
            raise ValueError("Bulk report batch mismatch")
        validate_evidence(batch.draft, batch.reviews)


def save_bulk(report: BulkReport, *, root: Path | None = None) -> Path:
    validate_bulk(report)
    payload = report.model_dump_json(indent=2).encode("utf-8")
    if len(payload) > MAX_BULK_BYTES:
        raise ValueError("Bulk report exceeds storage limit")
    target = _path(report.collection.org.org_id, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def load_bulk(org_id: str, *, root: Path | None = None) -> BulkReport | None:
    try:
        target = _path(org_id, root)
        if target.is_symlink() or target.stat().st_size > MAX_BULK_BYTES:
            return None
        payload = target.read_bytes()
        report = BulkReport.model_validate_json(payload)
        if report.collection.org.org_id != org_id:
            return None
        validate_bulk(report)
        return report
    except (OSError, ValueError, ValidationError, EvidenceValidationError, UrlError):
        return None


def run_bulk(
    url: str, *, refresh: bool = False,
    progress: Callable[[str], None] | None = None,
    preview: Callable[[CollectionResult], None] | None = None,
    root: Path | None = None,
) -> BulkReport:
    org = normalize_org_url(url)
    report = None if refresh else load_bulk(org.org_id, root=root)
    if report is not None and report.collection.org.source != "yandex":
        report = None
    if report is None:
        if progress:
            progress("Собираем отзывы для полного анализа…")
        collection = run_collection(
            org, preview=preview, limit=BULK_MAX_REVIEWS,
            timeout_s=BULK_COLLECT_TIMEOUT_S,
        )
        _, skipped = split_reviews(collection.reviews)
        report = BulkReport(
            collection=collection, batches=[], skipped_review_ids=skipped,
            analysis_started_at=datetime.now(timezone.utc),
            model_name=os.environ.get("MODEL_NAME", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
            complete=False,
        )
        save_bulk(report, root=root)
    return analyze_bulk_report(report, progress=progress, root=root)


def analyze_bulk_report(
    report: BulkReport, *, progress: Callable[[str], None] | None = None,
    root: Path | None = None,
    max_new_batches: int | None = None,
) -> BulkReport:
    if max_new_batches is not None and max_new_batches < 1:
        raise ValueError("max_new_batches must be positive")
    expected, _ = split_reviews(report.collection.reviews)
    first_pending = len(report.batches)
    final_index = len(expected) if max_new_batches is None else min(len(expected), first_pending + max_new_batches)
    for index in range(first_pending, final_index):
        selected = expected[index]
        if progress:
            progress(f"Анализируем часть {index + 1} из {len(expected)} · {len(selected)} отзывов…")
        started = perf_counter()
        draft = analyze_reviews(
            report.collection, selected, progress=progress, model_name=report.model_name
        )
        validate_evidence(draft, selected)
        report.batches.append(BatchResult(
            reviews=selected, draft=draft, analysis_seconds=perf_counter() - started,
        ))
        save_bulk(report, root=root)
    report.complete = len(report.batches) == len(expected)
    save_bulk(report, root=root)
    return report


def batch_bundle(report: BulkReport, index: int) -> ReportBundle:
    batch = report.batches[index]
    return ReportBundle(
        collection=report.collection, analyzed_reviews=batch.reviews,
        model_name=report.model_name,
        analysis_started_at=report.analysis_started_at,
        analysis_seconds=batch.analysis_seconds, draft=batch.draft,
        warnings=[*report.collection.warnings, f"Часть {index + 1} из {len(report.batches)} полного анализа."],
    )


def render_bulk_markdown(report: BulkReport) -> str:
    validate_bulk(report)
    header = (
        f"# Полный анализ: {_safe_markdown(report.collection.org_name)}\n\n"
        f"Собрано: {len(report.collection.reviews)}; "
        f"проанализировано: {sum(len(batch.reviews) for batch in report.batches)}; "
        f"частей: {len(report.batches)}. "
        f"Статус: {'завершён' if report.complete else 'частичный'}.\n\n"
    )
    sections = [f"## Часть {index + 1}\n\n{render_markdown(batch_bundle(report, index))}"
                for index in range(len(report.batches))]
    return header + "\n\n".join(sections)
