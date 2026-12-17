from scripts import check_llm


def test_check_llm_prints_only_model_health_and_duration(monkeypatch, capsys):
    monkeypatch.setattr(check_llm, "run_codex_json", lambda *args, **kwargs: {"ok": True})
    assert check_llm.main() == 0
    output = capsys.readouterr().out
    assert "model_name:" in output
    assert "ok: true" in output.lower()
    assert "duration_seconds:" in output


def test_check_llm_returns_failure_for_false_probe(monkeypatch, capsys):
    monkeypatch.setattr(check_llm, "run_codex_json", lambda *args, **kwargs: {"ok": False})
    assert check_llm.main() == 1
    assert "ok: false" in capsys.readouterr().out.lower()


def test_both_checks_quick_even_if_full_fails(monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "full")
    monkeypatch.setenv("QUICK_MODEL_NAME", "quick")
    calls = []

    def probe(prompt, schema, *, model_name):
        calls.append(model_name)
        return {"ok": model_name == "quick"}

    monkeypatch.setattr(check_llm, "run_codex_json", probe)
    assert check_llm.main(both=True) == 1
    assert calls == ["full", "quick"]


def test_both_avoids_duplicate_request(monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "shared")
    monkeypatch.setenv("QUICK_MODEL_NAME", "shared")
    calls = []
    monkeypatch.setattr(check_llm, "check_model", lambda name: calls.append(name) or 0)
    assert check_llm.main(both=True) == 0
    assert calls == ["shared"]
