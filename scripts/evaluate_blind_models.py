"""Compare Sol and Terra on the same blinded synthetic reviews."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from review_insights.llm import analyze_reviews
from review_insights.models import ReportDraft
from review_insights.reporting import validate_evidence
from scripts.evaluate_topics import ROOT, build_collection, score


CASES = ROOT / "evaluation" / "blinded_golden.json"
OUTPUT = ROOT / "evaluation" / "blinded_models.json"
MODELS = ("gpt-6.1-sol", "gpt-6.1-terra")


def evaluate(cases, collection, entry):
    draft = ReportDraft.model_validate(entry["draft"])
    validate_evidence(draft, collection.reviews)
    return {"model": entry["model"], "analysis_seconds": entry["analysis_seconds"],
            **score(cases, draft)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-model", action="store_true", help="Run both models and replace saved answers")
    args = parser.parse_args(argv)
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    collection = build_collection(cases)
    # Hash parsed content so Git's Windows/Linux line endings cannot change the input ID.
    fingerprint = hashlib.sha256(json.dumps(cases, ensure_ascii=False, sort_keys=True,
                                          separators=(",", ":")).encode("utf-8")).hexdigest()
    if args.run_model:
        entries = []
        for model in MODELS:
            started = perf_counter()
            draft = analyze_reviews(collection, collection.reviews, model_name=model)
            validate_evidence(draft, collection.reviews)
            entry = {"model": model, "analysis_seconds": round(perf_counter() - started, 1),
                     "draft": draft.model_dump(mode="json")}
            entries.append(entry)
            print(json.dumps(evaluate(cases, collection, entry), ensure_ascii=False), flush=True)
            OUTPUT.write_text(json.dumps({"golden_sha256": fingerprint, "runs": entries},
                                         ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        saved = json.loads(OUTPUT.read_text(encoding="utf-8"))
        if saved["golden_sha256"] != fingerprint:
            raise ValueError("Blinded set has changed; rerun both models")
        entries = saved["runs"]
    print(json.dumps([evaluate(cases, collection, entry) for entry in entries],
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
