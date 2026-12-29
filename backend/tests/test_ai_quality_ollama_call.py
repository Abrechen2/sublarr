"""The request the AI quality check sends to Ollama (model choice, errors)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from services import ai_quality


def _settings(model=""):
    return SimpleNamespace(
        ai_quality_model=model, ollama_url="http://ollama.invalid", request_timeout=5
    )


def _answer(monkeypatch, body):
    response = MagicMock()
    response.json.return_value = body
    post = MagicMock(return_value=response)
    monkeypatch.setattr(ai_quality.requests, "post", post)
    return post


@pytest.mark.parametrize(("own", "sent"), [("", "backend-model"), ("judge", "judge")])
def test_uses_its_own_model_or_the_one_of_the_ollama_backend(monkeypatch, own, sent):
    monkeypatch.setattr("ollama_model_setting.effective_ollama_model", lambda: "backend-model")
    monkeypatch.setattr(ai_quality, "_parse_verdict_json", lambda content: {"raw": content})
    post = _answer(monkeypatch, {"message": {"content": "{}"}})

    verdict, model = ai_quality._call_ollama(["Hallo"], "de", _settings(own))

    assert model == sent
    assert post.call_args.kwargs["json"]["model"] == sent
    assert verdict == {"raw": "{}"}


def test_an_error_in_the_answer_is_raised(monkeypatch):
    monkeypatch.setattr("ollama_model_setting.effective_ollama_model", lambda: "m")
    _answer(monkeypatch, {"error": "model not found"})

    with pytest.raises(RuntimeError, match="model not found"):
        ai_quality._call_ollama(["Hallo"], "de", _settings())
