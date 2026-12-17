"""Check access to the configured models."""

import argparse
import os
import time

from review_insights.config import DEFAULT_MODEL, DEFAULT_QUICK_MODEL
from review_insights.openai_api import configure_llm
from review_insights.llm import run_codex_json


_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
_PROMPT = "Верни только JSON с ok=true. Не используй инструменты."


def check_model(model_name: str) -> int:
    started = time.perf_counter()
    ok = False
    try:
        response = run_codex_json(_PROMPT, _SCHEMA, model_name=model_name)
        ok = type(response.get("ok")) is bool and response["ok"] is True
    except Exception:
        # The smoke command prints status only; private CLI diagnostics stay in temp files.
        ok = False
    duration = time.perf_counter() - started
    print(f"model_name: {model_name}")
    print(f"ok: {str(ok).lower()}")
    print(f"duration_seconds: {duration:.1f}")
    return 0 if ok else 1


def main(*, both: bool = False) -> int:
    full = os.environ.get("MODEL_NAME", "").strip() or DEFAULT_MODEL
    result = check_model(full)
    if both:
        quick = os.environ.get("QUICK_MODEL_NAME", "").strip() or DEFAULT_QUICK_MODEL
        if quick != full:
            result = max(result, check_model(quick))
    return result


if __name__ == "__main__":
    configure_llm()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="Also check the quick analysis model")
    raise SystemExit(main(both=parser.parse_args().both))
