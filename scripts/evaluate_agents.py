"""Recalculate the saved one-stage versus two-stage agent experiment."""

import hashlib
import json
from pathlib import Path

from review_insights.models import ReportDraft
from review_insights.reporting import validate_evidence
from scripts.evaluate_topics import _pairs, build_collection, load_cases, pair_metrics, score


ROOT = Path(__file__).resolve().parents[1]


def evaluate() -> dict:
    cases = load_cases()
    collection = build_collection(cases)
    saved = json.loads((ROOT / "evaluation" / "agent_comparison.json").read_text(encoding="utf-8"))
    fingerprint = hashlib.sha256((ROOT / "evaluation" / "golden.json").read_bytes()).hexdigest()
    if saved["golden_sha256"] != fingerprint or len(saved["parts"]) != 2:
        raise ValueError("Agent comparison uses a different golden set")

    baseline = json.loads((ROOT / "evaluation" / "model_output.json").read_text(encoding="utf-8"))
    if baseline["golden_sha256"] != fingerprint:
        raise ValueError("Single-agent baseline uses a different golden set")
    single = ReportDraft.model_validate(baseline["draft"])
    validate_evidence(single, collection.reviews)

    parts = []
    for index, item in enumerate(saved["parts"]):
        draft = ReportDraft.model_validate(item["draft"])
        validate_evidence(draft, collection.reviews[index::2])
        parts.append(draft)

    groups = saved["merged"]["groups"]
    source_ids = {review_id for part in parts for theme in part.themes
                  if theme.scope == "place" for review_id in theme.supporting_review_ids}
    grouped_ids = {review_id for group in groups for review_id in group["review_ids"]}
    if grouped_ids != source_ids:
        raise ValueError("Synthesis omitted or invented supporting review IDs")

    ids = [item["id"] for item in cases]
    labels = {item["id"]: item["topic"] for item in cases}
    expected = _pairs(ids, lambda left, right:
                      labels[left] == labels[right] and labels[left] != "off_topic")
    memberships = {review_id: {index for index, group in enumerate(groups)
                              if review_id in group["review_ids"]} for review_id in ids}
    predicted = _pairs(ids, lambda left, right: bool(memberships[left] & memberships[right]))
    baseline_score = score(cases, single)
    return {
        "case_count": len(cases),
        "one_agent": {
            "seconds": baseline["analysis_seconds"],
            "calls": 1,
            "pairwise": baseline_score["model_pairwise"],
            "verified_quotes": sum(len(theme.evidence) for theme in single.themes),
        },
        "two_stage": {
            "seconds": round(sum(item["seconds"] for item in saved["parts"])
                             + saved["merged"]["seconds"], 1),
            "calls": 3,
            "pairwise": pair_metrics(expected, predicted),
            "verified_quotes": sum(len(theme.evidence) for part in parts for theme in part.themes),
        },
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
