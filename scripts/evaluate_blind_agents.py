"""Compare one Terra call with two Terra analyses and a synthesis call."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from review_insights.llm import analyze_reviews, run_codex_json
from review_insights.models import ReportDraft
from review_insights.reporting import validate_evidence
from scripts.evaluate_topics import _pairs, build_collection, pair_metrics, score


ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evaluation" / "blinded_golden.json"
BASELINE = ROOT / "evaluation" / "blinded_models.json"
OUTPUT = ROOT / "evaluation" / "blinded_agent_comparison.json"
MODEL = "gpt-6.1-terra"
MERGE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"groups": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "properties": {"review_ids": {"type": "array", "items": {"type": "string"}}},
        "required": ["review_ids"],
    }}},
    "required": ["groups"],
}


def fingerprint(cases):
    return hashlib.sha256(json.dumps(cases, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def evaluate(cases, collection, saved):
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    if base["golden_sha256"] != fingerprint(cases) or saved["golden_sha256"] != fingerprint(cases):
        raise ValueError("The saved responses use a different blinded set")
    single_entry = next(item for item in base["runs"] if item["model"] == MODEL)
    single = ReportDraft.model_validate(single_entry["draft"])
    validate_evidence(single, collection.reviews)
    parts = []
    for index, entry in enumerate(saved["parts"]):
        draft = ReportDraft.model_validate(entry["draft"])
        validate_evidence(draft, collection.reviews[index::2])
        parts.append(draft)
    ids = [item["id"] for item in cases]
    allowed = {review_id for part in parts for theme in part.themes
               if theme.scope == "place" for review_id in theme.supporting_review_ids}
    groups = saved["merged"]["groups"]
    grouped = [review_id for group in groups for review_id in group["review_ids"]]
    if set(grouped) != allowed or any(len(group["review_ids"]) != len(set(group["review_ids"])) for group in groups):
        raise ValueError("Synthesis duplicated, omitted or invented supporting review IDs")
    labels = {item["id"]: item["topic"] for item in cases}
    expected = _pairs(ids, lambda left, right:
                      labels[left] == labels[right] and labels[left] != "off_topic")
    membership = {review_id: {index for index, group in enumerate(groups)
                              if review_id in group["review_ids"]} for review_id in ids}
    predicted = _pairs(ids, lambda left, right: bool(membership[left] & membership[right]))
    return {
        "case_count": len(cases),
        "one_agent": {"seconds": single_entry["analysis_seconds"], "calls": 1,
                      "pairwise": score(cases, single)["model_pairwise"]},
        "two_stage": {"seconds": round(sum(item["seconds"] for item in saved["parts"])
                                       + saved["merged"]["seconds"], 1), "calls": 3,
                      "pairwise": pair_metrics(expected, predicted)},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-model", action="store_true", help="Run three Terra calls and save responses")
    args = parser.parse_args(argv)
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    collection = build_collection(cases)
    if args.run_model:
        parts = []
        for index in range(2):
            reviews = collection.reviews[index::2]
            started = perf_counter()
            draft = analyze_reviews(collection, reviews, model_name=MODEL)
            validate_evidence(draft, reviews)
            parts.append({"seconds": round(perf_counter() - started, 1),
                          "draft": draft.model_dump(mode="json")})
        allowed = sorted({review_id for part in parts for theme in part["draft"]["themes"]
                          if theme["scope"] == "place" for review_id in theme["supporting_review_ids"]})
        prompt = (
            "Объедини одинаковые темы из двух результатов анализа отзывов. "
            "Верни только группы review_ids. Каждая группа означает одну смысловую тему. "
            "Используй все ID из allowed_ids; другие ID запрещены. "
            "Если один отзыв поддерживает разные темы, он может быть в нескольких группах. "
            "Не используй исходные метки тем из эталона.\n"
            + json.dumps({"allowed_ids": allowed, "parts": [item["draft"] for item in parts]},
                         ensure_ascii=False)
        )
        started = perf_counter()
        merged = run_codex_json(prompt, MERGE_SCHEMA, model_name=MODEL)
        saved = {"golden_sha256": fingerprint(cases), "model": MODEL, "parts": parts,
                 "merged": {"seconds": round(perf_counter() - started, 1), **merged}}
        result = evaluate(cases, collection, saved)
        OUTPUT.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        saved = json.loads(OUTPUT.read_text(encoding="utf-8"))
        result = evaluate(cases, collection, saved)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
