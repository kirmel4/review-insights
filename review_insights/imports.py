"""Import review exports from another public review platform."""

import csv
import hashlib
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from review_insights import bulk
from review_insights.config import BULK_MAX_REVIEWS
from review_insights.models import BulkReport, CollectionResult, OrgRef, Review
from review_insights.reporting import _checked_external_url
from review_insights.selection import make_review_id


MAX_CSV_BYTES = 4 * 1024 * 1024


def parse_reviews_csv(data: bytes, org_name: str, source_url: str) -> CollectionResult:
    if not 1 <= len(data) <= MAX_CSV_BYTES:
        raise ValueError("CSV должен быть непустым и не больше 4 МиБ.")
    org_name = org_name.strip()
    if not 1 <= len(org_name) <= 160:
        raise ValueError("Укажите название организации до 160 символов.")
    source_url = _checked_external_url(source_url.strip())
    org_id = str(int.from_bytes(
        hashlib.sha256((source_url + "\n" + org_name).encode("utf-8")).digest()[:8], "big"
    ))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV должен быть в кодировке UTF-8.") from exc
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    if not reader.fieldnames or "text" not in reader.fieldnames:
        raise ValueError("В CSV нужна колонка text; доступны rating, published_at, source_url.")
    reviews: list[Review] = []
    for row_number, row in enumerate(reader, start=2):
        if len(reviews) >= BULK_MAX_REVIEWS:
            raise ValueError(f"CSV содержит более {BULK_MAX_REVIEWS} отзывов.")
        body = (row.get("text") or "").strip()
        if not body or len(body) > 60_000:
            raise ValueError(f"Строка {row_number}: текст отзыва пустой или слишком длинный.")
        raw_rating = (row.get("rating") or "").strip()
        try:
            rating = int(raw_rating) if raw_rating else None
        except ValueError as exc:
            raise ValueError(f"Строка {row_number}: оценка должна быть числом от 1 до 5.") from exc
        if rating is not None and not 1 <= rating <= 5:
            raise ValueError(f"Строка {row_number}: оценка должна быть от 1 до 5.")
        raw_date = (row.get("published_at") or "").strip()
        try:
            published_at = datetime.fromisoformat(raw_date.replace("Z", "+00:00")) if raw_date else None
        except ValueError as exc:
            raise ValueError(f"Строка {row_number}: дата должна быть в ISO 8601.") from exc
        if published_at is not None and published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=timezone.utc)
        review_url = _checked_external_url((row.get("source_url") or source_url).strip())
        reviews.append(Review(
            review_id=make_review_id(org_id, body, raw_date, rating),
            text=body, rating=rating, published_at=published_at,
            date_label=raw_date, source_url=review_url,
        ))
    if not reviews:
        raise ValueError("В CSV нет отзывов.")
    return CollectionResult(
        org=OrgRef(org_id=org_id, url=source_url, source="csv"),
        org_name=org_name, collected_at=datetime.now(timezone.utc),
        source_review_count=None, source_rating_count=None, source_rating=None,
        reviews=reviews, stop_reason="exhausted", sort_mode="default",
        warnings=["Отзывы загружены пользователем из CSV; происхождение и полнота выгрузки не проверены."],
    )


def analyze_import(
    data: bytes, org_name: str, source_url: str, *, root: Path | None = None,
    progress: Callable[[str], None] | None = None,
) -> BulkReport:
    collection = parse_reviews_csv(data, org_name, source_url)
    saved = bulk.load_bulk(collection.org.org_id, root=root)
    if (saved is not None and saved.collection.org.source == "csv"
            and saved.collection.reviews == collection.reviews):
        if saved.complete:
            return saved
        report = saved
    else:
        _, skipped = bulk.split_reviews(collection.reviews)
        report = BulkReport(
            collection=collection, batches=[], skipped_review_ids=skipped,
            analysis_started_at=datetime.now(timezone.utc),
            model_name=bulk.os.environ.get("MODEL_NAME", bulk.DEFAULT_MODEL).strip() or bulk.DEFAULT_MODEL,
            complete=False,
        )
        bulk.save_bulk(report, root=root)
    return bulk.analyze_bulk_report(report, progress=progress, root=root)
