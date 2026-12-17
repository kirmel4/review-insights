import os
import json
from unittest.mock import Mock

import pytest

from review_insights import llm, openai_api
from review_insights.models import ModelAccessError, ModelResponseError, ReportDraft


@pytest.fixture
def api(monkeypatch):
    for name in ("MODEL_NAME", "QUICK_MODEL_NAME", "OPENAI_MODEL", "OPENAI_QUICK_MODEL"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    connection = Mock()
    monkeypatch.setattr(openai_api, "HTTPSConnection", lambda *a, **kw: connection)
    openai_api.configure_llm()
    return connection


def test_api_report(api, valid_draft):
    response = api.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps({
        "status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": valid_draft.model_dump_json()}]}]})
    schema = ReportDraft.model_json_schema()
    result = llm.run_codex_json("test", schema, model_name=os.environ["QUICK_MODEL_NAME"])
    assert ReportDraft.model_validate(result) == valid_draft
    assert api.request.call_args.args == ("POST", "/v1/responses")
    body = json.loads(api.request.call_args.kwargs["body"])
    assert body["model"] == "gpt-6.1-terra"
    assert body["text"]["format"]["schema"] == schema
    assert not body["store"]
    assert os.environ["MODEL_NAME"] == "gpt-6.1-sol"
    assert api.request.call_args.kwargs["headers"]["Authorization"] == "Bearer test-only"


@pytest.mark.parametrize("status", [401, 429, 500])
def test_errors_are_safe(api, status):
    api.getresponse.return_value.status = status
    with pytest.raises(ModelAccessError if status < 500 else ModelResponseError) as error:
        llm.run_codex_json("test", ReportDraft.model_json_schema())
    assert "test-only" not in str(error.value)
    api.close.assert_called_once()


def test_no_key_no_request(api, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    with pytest.raises(ModelAccessError):
        openai_api.configure_llm()
    api.request.assert_not_called()
