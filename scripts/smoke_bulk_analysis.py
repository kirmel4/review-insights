"""Analyze one batch from a saved public collection without recollecting."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

from review_insights import bulk
from review_insights.models import BulkReport, CollectionResult


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection", required=True, help="JSON collection inside artifacts/")
    args = parser.parse_args()
    artifacts = Path(__file__).resolve().parents[1] / "artifacts"
    source = (artifacts / args.collection).resolve()
    if artifacts.resolve() not in source.parents or source.suffix != ".json":
        parser.error("--collection must be a JSON file inside artifacts/")
    collection = CollectionResult.model_validate_json(source.read_bytes())
    _, skipped = bulk.split_reviews(collection.reviews)
    root = artifacts / "bulk-smoke"
    report = bulk.load_bulk(collection.org.org_id, root=root)
    if report is None or report.collection.reviews != collection.reviews:
        report = BulkReport(
            collection=collection, batches=[], skipped_review_ids=skipped,
            analysis_started_at=datetime.now(timezone.utc),
            model_name=bulk.os.environ.get("MODEL_NAME", bulk.DEFAULT_MODEL).strip() or bulk.DEFAULT_MODEL,
            complete=False,
        )
        bulk.save_bulk(report, root=root)
    report = bulk.analyze_bulk_report(report, root=root, max_new_batches=1, progress=print)
    print(f"collected_count: {len(report.collection.reviews)}")
    print(f"analyzed_count: {sum(len(batch.reviews) for batch in report.batches)}")
    print(f"batch_count: {len(report.batches)}")
    print(f"complete: {report.complete}")
    print(f"saved_to: {root / (collection.org.org_id + '.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
