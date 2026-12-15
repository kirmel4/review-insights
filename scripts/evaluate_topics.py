"""Reproducible small evaluation of semantic review grouping."""

import argparse
import hashlib
import itertools
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from review_insights.config import DEFAULT_MODEL
from review_insights.llm import analyze_reviews
from review_insights.models import CollectionResult, OrgRef, ReportDraft, Review
from review_insights.reporting import validate_evidence


ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "evaluation" / "golden.json"
RESULT = ROOT / "evaluation" / "model_output.json"
URL = "https://yandex.ru/maps/org/uchebnoe_kafe/1234567890/reviews/"
STOPWORDS = {"в", "на", "и", "за", "по", "с", "со", "для", "от", "к", "а", "но", "этот", "эти", "очень", "только", "меня", "был", "была"}


def load_cases() -> list[dict]:
    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))
    if len(cases) != len({item["id"] for item in cases}):
        raise ValueError("Duplicate golden review ID")
    return cases


def build_collection(cases: list[dict]) -> CollectionResult:
    start = datetime(2026, 9, 1, tzinfo=timezone.utc)
    reviews = [Review(
        review_id=item["id"], text=item["text"], rating=item["rating"],
        published_at=start + timedelta(days=index), date_label=str(index + 1),
        source_url=URL,
    ) for index, item in enumerate(cases)]
    return CollectionResult(
        org=OrgRef(org_id="1234567890", url=URL), org_name="Учебная кофейня",
        collected_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        source_review_count=len(reviews), source_rating_count=len(reviews),
        source_rating=None, reviews=reviews, stop_reason="exhausted",
        sort_mode="newest", warnings=["Синтетический набор для оценки, не отзывы реальной организации."],
    )


def _pairs(ids: list[str], matching) -> set[tuple[str, str]]:
    return {(a, b) for a, b in itertools.combinations(ids, 2) if matching(a, b)}


def pair_metrics(expected: set[tuple[str, str]], predicted: set[tuple[str, str]]) -> dict:
    true_positive = len(expected & predicted)
    precision = true_positive / len(predicted) if predicted else 0.0
    recall = true_positive / len(expected) if expected else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"true_positive": true_positive, "predicted_pairs": len(predicted),
            "expected_pairs": len(expected), "precision": round(precision, 3),
            "recall": round(recall, 3), "f1": round(f1, 3)}


def score(cases: list[dict], draft: ReportDraft) -> dict:
    ids = [item["id"] for item in cases]
    labels = {item["id"]: item["topic"] for item in cases}
    expected = _pairs(ids, lambda a, b: labels[a] == labels[b] and labels[a] != "off_topic")
    membership = {review_id: set() for review_id in ids}
    for theme in draft.themes:
        if theme.scope == "place":
            for review_id in theme.supporting_review_ids:
                membership[review_id].add(theme.theme_id)
    predicted = _pairs(ids, lambda a, b: bool(membership[a] & membership[b]))
    excluded = {item.review_id for item in draft.excluded_reviews if item.reason == "off_topic"}
    expected_offtopic = {item["id"] for item in cases if item["topic"] == "off_topic"}
    words = {item["id"]: set(re.findall(r"[а-яё]+", item["text"].lower())) - STOPWORDS for item in cases}
    lexical = _pairs(ids, lambda a, b: len(words[a] & words[b]) / len(words[a] | words[b]) >= 0.25 if words[a] | words[b] else False)
    return {
        "case_count": len(cases), "topic_count": len(draft.themes),
        "evidence_quotes": sum(len(theme.evidence) for theme in draft.themes),
        "model_pairwise": pair_metrics(expected, predicted),
        "lexical_jaccard_baseline": pair_metrics(expected, lexical),
        "off_topic_detected": len(excluded & expected_offtopic),
        "off_topic_expected": len(expected_offtopic),
        "off_topic_false_positives": len(excluded - expected_offtopic),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-model", action="store_true", help="Run one live LLM analysis and replace saved output")
    args = parser.parse_args(argv)
    cases = load_cases()
    collection = build_collection(cases)
    fingerprint = hashlib.sha256(GOLDEN.read_bytes()).hexdigest()
    if args.run_model:
        started = perf_counter()
        draft = analyze_reviews(collection, collection.reviews)
        validate_evidence(draft, collection.reviews)
        result = {
            "golden_sha256": fingerprint,
            "model": os.environ.get("MODEL_NAME", DEFAULT_MODEL),
            "analysis_seconds": round(perf_counter() - started, 1),
            "draft": draft.model_dump(mode="json"),
        }
        RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        result = json.loads(RESULT.read_text(encoding="utf-8"))
        if result["golden_sha256"] != fingerprint:
            raise ValueError("Golden set has changed; rerun the model explicitly")
        draft = ReportDraft.model_validate(result["draft"])
        validate_evidence(draft, collection.reviews)
    print(json.dumps({"model": result["model"], "analysis_seconds": result["analysis_seconds"],
                      **score(cases, draft)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
