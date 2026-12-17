"""Server-side OpenAI Responses API adapter for structured reports."""

import json
import os
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from dotenv import dotenv_values

from review_insights.models import (
    InvalidModelOutputError, ModelAccessError, ModelResponseError, ModelTimeoutError,
)


def configure_llm():
    """Load only LLM settings at application startup, never in the browser worker."""
    settings = dotenv_values(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    for name in ("LLM_PROVIDER", "OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_QUICK_MODEL"):
        if settings.get(name):
            os.environ.setdefault(name, settings[name])
    provider = os.getenv("LLM_PROVIDER", "codex")
    if provider == "codex":
        return
    if provider != "openai":
        raise ModelAccessError("Укажите LLM_PROVIDER=codex или openai.")
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise ModelAccessError("Укажите OPENAI_API_KEY в .env и перезапустите приложение.")
    os.environ["MODEL_NAME"] = os.getenv("OPENAI_MODEL", "").strip() or "gpt-6.1-sol"
    os.environ["QUICK_MODEL_NAME"] = os.getenv("OPENAI_QUICK_MODEL", "").strip() or "gpt-6.1-terra"


def request_json(prompt, schema, model, timeout):
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise ModelAccessError("Не задан OPENAI_API_KEY.")
    body = json.dumps({
        "model": model, "input": prompt, "store": False,
        "max_output_tokens": 8192,
        "text": {"format": {"type": "json_schema", "name": "result",
                            "schema": schema, "strict": True}},
    }).encode()
    connection = HTTPSConnection("api.openai.com", timeout=timeout)
    try:
        connection.request("POST", "/v1/responses", body=body, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        })
        response = connection.getresponse()
        if response.status in (401, 403, 404):
            raise ModelAccessError("Проверьте ключ OpenAI API и доступ к модели.")
        if response.status == 429:
            raise ModelAccessError("Проверьте баланс и лимиты OpenAI API.")
        if response.status != 200:
            raise ModelResponseError(f"Ошибка OpenAI API (HTTP {response.status}).")
        data = json.loads(response.read())
        if data.get("status") != "completed":
            raise ModelResponseError("OpenAI API не завершил ответ.")
        for item in data["output"]:
            if item.get("type") == "message":
                for part in item["content"]:
                    if part.get("type") == "output_text":
                        result = json.loads(part["text"])
                        if isinstance(result, dict):
                            return result
        raise ModelResponseError("OpenAI API не вернул структурированный ответ.")
    except TimeoutError:
        raise ModelTimeoutError("Истекло время ожидания OpenAI API.") from None
    except (OSError, HTTPException):
        raise ModelResponseError("Ошибка соединения с OpenAI API.") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise InvalidModelOutputError("Некорректный ответ OpenAI API.") from None
    finally:
        connection.close()
