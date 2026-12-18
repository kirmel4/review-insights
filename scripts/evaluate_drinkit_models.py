"""Compare Sol and Terra on the same saved 50 real Drinkit reviews."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from review_insights.llm import analyze_reviews
from review_insights.models import CollectionResult, ReportDraft
from review_insights.reporting import validate_evidence


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "evaluation" / "drinkit_50.json"
OUTPUT = ROOT / "evaluation" / "drinkit_model_comparison.json"
MODELS = ("gpt-6.1-sol", "gpt-6.1-terra")


def input_hash(collection: CollectionResult) -> str:
    payload = [(review.review_id, review.text, review.rating) for review in collection.reviews]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def summarize(collection: CollectionResult, run: dict) -> dict:
    draft = ReportDraft.model_validate(run["draft"])
    validate_evidence(draft, collection.reviews)
    place_themes = [theme for theme in draft.themes if theme.scope == "place"]
    covered = {review_id for theme in place_themes for review_id in theme.supporting_review_ids}
    problem_ids = {review_id for theme in place_themes if theme.kind == "problem"
                   for review_id in theme.supporting_review_ids}
    low_rating_ids = {review.review_id for review in collection.reviews
                      if review.rating is not None and review.rating < 5}
    return {
        "model": run["model"],
        "analysis_seconds": run["analysis_seconds"],
        "place_themes": len(place_themes),
        "strengths": sum(theme.kind == "strength" for theme in place_themes),
        "problems": sum(theme.kind == "problem" for theme in place_themes),
        "covered_reviews": len(covered),
        "low_rating_reviews_in_problems": len(low_rating_ids & problem_ids),
        "low_rating_reviews": len(low_rating_ids),
        "verified_quotes": sum(len(theme.evidence) for theme in draft.themes),
        "excluded_reviews": len(draft.excluded_reviews),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-model", action="store_true", help="Run both models and save their full answers")
    args = parser.parse_args(argv)
    collection = CollectionResult.model_validate_json(INPUT.read_text(encoding="utf-8"))
    if len(collection.reviews) != 50 or len({r.review_id for r in collection.reviews}) != 50:
        raise ValueError("The experiment requires 50 distinct reviews")
    fingerprint = input_hash(collection)
    saved = {"input_sha256": fingerprint, "runs": []}
    if OUTPUT.exists():
        saved = json.loads(OUTPUT.read_text(encoding="utf-8"))
        if saved["input_sha256"] != fingerprint:
            raise ValueError("The saved input has changed; remove the old results before rerunning")
    if args.run_model:
        existing = {run["model"] for run in saved["runs"]}
        for model in MODELS:
            if model in existing:
                continue
            started = perf_counter()
            draft = analyze_reviews(collection, collection.reviews, model_name=model)
            validate_evidence(draft, collection.reviews)
            run = {"model": model, "analysis_seconds": round(perf_counter() - started, 1),
                   "draft": draft.model_dump(mode="json")}
            saved["runs"].append(run)
            OUTPUT.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(summarize(collection, run), ensure_ascii=False), flush=True)
    if not saved["runs"]:
        raise ValueError("No saved runs; use --run-model")
    print(json.dumps([summarize(collection, run) for run in saved["runs"]], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
