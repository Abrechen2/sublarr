"""Ollama reachability check used by the health endpoints.

This module used to carry a complete second translation client — its own
prompt builder, batching and retries — that nothing in production called any
more. The live translation path is ``translation.ollama.OllamaBackend`` with
the prompt built by ``translation.llm_utils``. The dead copy was removed
because code-intelligence tools resolved "the prompt builder" to it, pointing
anyone about to edit the live one at the wrong blast radius (Forgejo #29).
"""

import logging

import requests

from config import get_settings
from ollama_model_setting import effective_ollama_model
from security_utils import get_with_checked_redirects

logger = logging.getLogger(__name__)


def check_ollama_health(url: str | None = None, model: str | None = None):
    """Check if Ollama is reachable and the model is available.

    ``url`` / ``model`` default to the saved settings; the setup wizard and
    the backend test pass the values from the form, so a test checks what the
    user typed, not what was saved before (#61 A10). The Ollama translation
    backend uses this same check.

    Returns:
        tuple: (is_healthy: bool, message: str)
    """
    settings = get_settings()
    url = (url or settings.ollama_url or "").rstrip("/")
    model = model or effective_ollama_model()
    try:
        resp = get_with_checked_redirects(f"{url}/api/tags", allow_loopback=True, timeout=10)
        if resp.status_code != 200:
            return False, f"Ollama returned status {resp.status_code}"
        try:
            data = resp.json()
        except ValueError:
            return False, "Ollama returned invalid JSON"
        models = [m["name"] for m in data.get("models", [])]
        if not any(model in name for name in models):
            return False, f"Model '{model}' not found. Available: {models}"
        return True, "OK"
    except requests.Timeout:
        return False, f"Ollama health check timed out at {_without_userinfo(url)}"
    except requests.ConnectionError:
        return False, f"Cannot connect to Ollama at {_without_userinfo(url)}"
    except Exception as e:
        from translation.base import redact_error

        return False, f"Ollama health check failed: {redact_error(e, _userinfo(url))}"


def _userinfo(url: str) -> list[str]:
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
    except ValueError:
        return []
    return [v for v in (parts.password, parts.username) if v]


def _without_userinfo(url: str) -> str:
    """The URL as it may be shown: credentials before the host removed (#127)."""
    from urllib.parse import urlsplit, urlunsplit

    try:
        parts = urlsplit(url)
        host = parts.netloc.rpartition("@")[2]
        return urlunsplit(parts._replace(netloc=host))
    except ValueError:
        return "<invalid url>"
