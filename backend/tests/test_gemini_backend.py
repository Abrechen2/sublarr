"""GeminiBackend tests — mocked requests.post."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBLARR_DB_PATH", str(tmp_path / "app.db"))
    from config import reload_settings

    reload_settings()
    from app import create_app

    app = create_app(testing=True)
    from extensions import db as sa_db

    with app.app_context():
        sa_db.create_all()
    yield app


@pytest.fixture
def reset_conc():
    from translation.concurrency import reset_for_tests

    reset_for_tests()


def _gemini(api_key="AIza-test", model=None):
    from translation.gemini import GeminiBackend

    return GeminiBackend(api_key=api_key, model=model)


def test_construction_requires_api_key():
    from translation.gemini import GeminiBackend

    with pytest.raises(ValueError, match="api_key"):
        GeminiBackend(api_key="", model="gemini-2.5-pro")


def test_default_model_and_prices():
    b = _gemini()
    assert b.name == "gemini"
    # gemini-2.5-pro is deprecated and auto-routed away on 2026-12-01 (#258)
    assert b.default_model == "gemini-3.8-flash"
    assert b.cost_per_1m_tokens_in == Decimal("1.50")
    assert b.cost_per_1m_tokens_out == Decimal("7.50")
    assert b.supports_glossary is True
    assert b.supports_batch is True


def test_build_request_converts_openai_to_gemini_shape():
    """Convert {role:system, content:...} → systemInstruction.parts."""
    b = _gemini()
    messages = [
        {"role": "system", "content": "translate to de"},
        {"role": "user", "content": "hello"},
    ]
    payload = b._build_request(messages, max_tokens=500)
    assert "systemInstruction" in payload
    assert payload["systemInstruction"]["parts"][0]["text"] == "translate to de"
    assert "contents" in payload
    assert payload["contents"][0]["role"] == "user"
    assert payload["contents"][0]["parts"][0]["text"] == "hello"
    # No top-level "system" or OpenAI-style messages
    assert "system" not in payload
    assert "messages" not in payload


def test_build_request_has_generation_config():
    """max_tokens should translate to generationConfig.maxOutputTokens."""
    b = _gemini()
    payload = b._build_request([{"role": "user", "content": "x"}], max_tokens=500)
    assert payload.get("generationConfig", {}).get("maxOutputTokens") == 500


def test_parse_response_extracts_tokens():
    from translation.llm_base import LLMResponse

    b = _gemini()
    raw = {
        "candidates": [
            {
                "content": {"parts": [{"text": "hallo\nwelt"}], "role": "model"},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 30,
            "candidatesTokenCount": 20,
            "totalTokenCount": 50,
        },
        "modelVersion": "gemini-2.5-pro",
    }
    resp = b._parse_response(raw)
    assert isinstance(resp, LLMResponse)
    assert resp.translations == ["hallo", "welt"]
    assert resp.tokens_in == 30
    assert resp.tokens_out == 20
    assert resp.finish_reason == "STOP"


def test_parse_response_safety_surfaces_as_content_filter():
    b = _gemini()
    raw = {
        "candidates": [
            {
                "content": {"parts": [{"text": ""}], "role": "model"},
                "finishReason": "SAFETY",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 10,
            "candidatesTokenCount": 0,
            "totalTokenCount": 10,
        },
        "modelVersion": "gemini-2.5-pro",
    }
    resp = b._parse_response(raw)
    assert resp.finish_reason == "content_filter"


def test_call_api_sends_api_key_in_header_not_url():
    """#127: the key travels in x-goog-api-key, never in the query string."""
    b = _gemini()
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {"parts": [{"text": "ok"}], "role": "model"},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 1,
            "candidatesTokenCount": 1,
            "totalTokenCount": 2,
        },
        "modelVersion": "gemini-2.5-pro",
    }
    with patch("translation.gemini.requests.post") as mock_post:
        mock_post.return_value = mock_resp
        b._call_api(
            {
                "systemInstruction": {"parts": [{"text": "x"}]},
                "contents": [{"role": "user", "parts": [{"text": "y"}]}],
                "generationConfig": {"maxOutputTokens": 100},
            },
            timeout_s=60,
        )
    call_args = mock_post.call_args
    url = call_args.args[0] if call_args.args else call_args.kwargs.get("url", "")
    assert "gemini-3.8-flash" in url
    assert "AIza-test" not in url and "key=" not in url
    headers = call_args.kwargs.get("headers") or {}
    assert headers.get("x-goog-api-key") == "AIza-test"
    assert "Authorization" not in headers


def _forbidden_with_key_in_url(key):
    """A 403 whose message carries the key, as requests formats it for a ?key= URL."""
    import requests

    resp = MagicMock()
    resp.raise_for_status.side_effect = requests.HTTPError(
        "403 Client Error: Forbidden for url: https://generativelanguage.googleapis.com"
        f"/v1beta/models/m:generateContent?key={key}&alt=json"
    )
    return resp


def test_forbidden_error_leaves_no_key_in_event_or_health_message(app, reset_conc):
    """#127: neither the stored event row nor the health message may carry the key."""
    import requests

    from translation.concurrency import get_concurrency

    key = "AIzaSyLeakCheck1234567890"
    get_concurrency().register("gemini", 2)
    b = _gemini(api_key=key)
    with patch("translation.gemini.requests.post", return_value=_forbidden_with_key_in_url(key)):
        with app.app_context(), pytest.raises(requests.HTTPError):
            b.translate_batch(["hi"], source_lang="en", target_lang="de")
        ok, message = b.health_check()

    assert not ok
    assert key not in message and "key=***" in message

    from db.models.translation import TranslationEvent
    from extensions import db

    with app.app_context():
        row = db.session.query(TranslationEvent).filter_by(backend="gemini").one()
        assert row.status == "error"
        assert key not in (row.error_msg or "")
        assert "Forbidden" in row.error_msg


def test_fallback_chain_stores_no_key_in_stats_or_result(app, reset_conc):
    """#127 follow-up: the manager's stats row and failure result stay clean too."""
    from translation import TranslationManager
    from translation.concurrency import get_concurrency

    key = "AIzaSyLeakCheck1234567890"
    get_concurrency().register("gemini", 2)
    manager = TranslationManager()
    manager._backends["gemini"] = _gemini(api_key=key)
    with (
        patch("translation.gemini.requests.post", return_value=_forbidden_with_key_in_url(key)),
        app.app_context(),
    ):
        result = manager.translate_with_fallback(["hi"], "en", "de", ["gemini"])

        from db.models.translation import TranslationBackendStats
        from extensions import db

        stats = db.session.get(TranslationBackendStats, "gemini")
        assert stats is not None and "Forbidden" in (stats.last_error or "")
        assert key not in stats.last_error
    assert result.success is False
    assert "Forbidden" in result.error and key not in result.error


def test_key_with_trailing_newline_is_stripped_and_never_echoed():
    """#127 follow-up: requests quotes repr(header value) in InvalidHeader."""
    from translation.base import redact_error
    from translation.gemini import GeminiBackend

    b = GeminiBackend(api_key="AIzaSyLeakCheck1234567890\n")
    assert b.api_key == "AIzaSyLeakCheck1234567890"
    with pytest.raises(ValueError, match="control"):
        GeminiBackend(api_key="AIzaSy\x00Leak")

    secret = "AIza/Leak+Check\n"
    message = (
        "Invalid return character in header value: 'AIza/Leak+Check\\n' "
        "url ?other=AIza%2FLeak%2BCheck"
    )
    redacted = redact_error(message, [secret])
    assert "AIza/Leak+Check" not in redacted and "AIza%2FLeak%2BCheck" not in redacted


def test_ollama_health_message_never_carries_url_credentials():
    """#127 follow-up: every caller of check_ollama_health gets a clean message."""
    import requests

    from ollama_client import check_ollama_health

    url = "http://user:hunter2secret@ollama.local:11434"
    for exc in (requests.ConnectionError("x"), requests.Timeout("x"), RuntimeError(url)):
        with patch("ollama_client.get_with_checked_redirects", side_effect=exc):
            ok, message = check_ollama_health(url, "m")
        assert not ok and "hunter2secret" not in message


def test_cost_calculation_matches_price_sheet():
    from translation.cost_tracker import calculate_llm_cost_micro_usd

    b = _gemini()
    # 1000 * 1.50/1M + 500 * 7.50/1M = 0.0015 + 0.00375 = 0.00525 = 5250 micro_usd
    cost = calculate_llm_cost_micro_usd(
        tokens_in=1000,
        tokens_out=500,
        price_in_per_1m=b.cost_per_1m_tokens_in,
        price_out_per_1m=b.cost_per_1m_tokens_out,
    )
    assert cost == 5250


def test_end_to_end_with_mock(app, reset_conc):
    from translation.concurrency import get_concurrency

    get_concurrency().register("gemini", 2)
    b = _gemini()

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {"parts": [{"text": "hallo\nwelt\ntest"}], "role": "model"},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 30,
            "candidatesTokenCount": 20,
            "totalTokenCount": 50,
        },
        "modelVersion": "gemini-2.5-pro",
    }
    with patch("translation.gemini.requests.post") as mock_post:
        mock_post.return_value = mock_resp
        with app.app_context():
            result = b.translate_batch(
                ["hi", "world", "test"],
                source_lang="en",
                target_lang="de",
            )
    assert result.success is True
    assert result.translated_lines == ["hallo", "welt", "test"]
