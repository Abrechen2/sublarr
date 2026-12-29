"""Abstract base class for translation backends and shared data models.

All translation backends implement the same interface: translate a batch of
subtitle lines from source to target language. Adapted from the SubtitleProvider
ABC pattern in providers/base.py.
"""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# Credential query parameters as an HTTP error quotes them in its URL
# ("403 Client Error: Forbidden for url: ...?key=<key>").
_SECRET_QUERY_RE = re.compile(r"(?i)([?&;](?:key|api[_-]?key|access[_-]?token|token)=)[^&\s'\"#)]+")
_SECRET_FIELD_RE = re.compile(r"(?i)key|token|secret|password")
_MIN_SECRET_LEN = 4


def _secret_forms(secrets) -> set[str]:
    """Each secret as an error text may quote it: raw, stripped, repr'd, URL-encoded.

    requests quotes ``repr(header value)`` in InvalidHeader, so a key with a
    trailing newline appears with a literal ``\\n`` that the raw form misses.
    """
    from urllib.parse import quote

    forms: set[str] = set()
    for secret in secrets:
        if not isinstance(secret, str):
            continue
        for raw in {secret, secret.strip()}:
            for form in (raw, repr(raw)[1:-1], quote(raw, safe="")):
                if len(form) >= _MIN_SECRET_LEN:
                    forms.add(form)
    return forms


def redact_error(text, secrets=()) -> str:
    """``str(text)`` with the given secrets and any credential shapes replaced.

    For error text that is stored (translation events) or shown in the UI
    (provider test). The value pass catches a key echoed anywhere; the pattern
    pass catches query parameters, bearer tokens and URL passwords.
    """
    from secret_redaction import REDACTED, redact

    text = str(text)
    for secret in sorted(_secret_forms(secrets), key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    text = _SECRET_QUERY_RE.sub(lambda m: m.group(1) + REDACTED, text)
    return redact(text, values=())


class TranslationContentError(Exception):
    """A backend answered, but the answer was unusable for *this* batch.

    Marker base class for failures that say nothing about backend health: the
    service was reachable and responded, only the content or shape of that
    response was wrong (wrong line count, refusal by a content filter). Such
    failures are per-batch and must not count towards the health circuit
    breaker — otherwise a handful of pathological subtitle files can trip the
    breaker and stall every unrelated translation behind it.

    Mirrors ``providers.base.ProviderNotApplicableError`` on the search side.
    """


@dataclass
class TranslationResult:
    """Result from a backend translation call."""

    translated_lines: list[str] = field(default_factory=list)
    backend_name: str = ""
    response_time_ms: float = 0
    characters_used: int = 0
    error: str | None = None
    success: bool = True
    #: Every backend that ran answered, but none with a usable answer for this batch.
    content_rejected: bool = False
    #: Positions of ``translated_lines`` that still hold the source text.
    kept_lines: list[int] = field(default_factory=list)


class TranslationBackend(ABC):
    """Abstract base class for translation backends.

    Providers implement three required methods (translate_batch, health_check,
    get_config_fields) and one optional method (get_usage).

    Class-level attributes for config UI and manager orchestration:
        name: Unique backend identifier (lowercase, e.g. "ollama", "deepl")
        display_name: Human-readable name for Settings UI
        config_fields: Declarative config field definitions for dynamic UI forms.
            Each dict: {"key": str, "label": str, "type": "text"|"password"|"number",
                        "required": bool, "default": str, "help": str}
        supports_glossary: Whether this backend supports glossary/terminology
        supports_batch: Whether translate_batch handles multiple lines natively
        max_batch_size: Maximum lines per batch call (0 = unlimited)
    """

    name: str = "unknown"
    display_name: str = "Unknown"
    config_fields: list[dict] = []
    # True when subtitle text stays on the user's own hardware.
    is_local: bool = False
    supports_glossary: bool = False
    supports_batch: bool = True
    max_batch_size: int = 0  # 0 = no limit

    def __init__(self, **config):
        self.config = config

    @abstractmethod
    def translate_batch(
        self,
        lines: list[str],
        source_lang: str,
        target_lang: str,
        glossary_entries: list[dict] | None = None,
        series_context: str | None = None,
        *,
        lookback: list[str] | None = None,
        lookahead: list[str] | None = None,
    ) -> TranslationResult:
        """Translate a batch of subtitle lines.

        Args:
            lines: List of subtitle text lines to translate
            source_lang: ISO 639-1 source language code
            target_lang: ISO 639-1 target language code
            glossary_entries: Optional list of {source_term, target_term} dicts
            series_context: Optional series/show context for the system prompt
            lookback: Optional lines BEFORE the batch, provided as context
                only. LLM backends may attach these to the prompt to resolve
                pronouns and maintain consistency across batch boundaries.
                Non-LLM backends (DeepL, Google, LibreTranslate) accept and
                IGNORE this argument — the context is LLM-specific.
            lookahead: Optional lines AFTER the batch, same semantics as
                ``lookback`` (context only, never translated).

        Returns:
            TranslationResult with translated_lines in same order as input
        """
        ...

    @abstractmethod
    def health_check(self) -> tuple[bool, str]:
        """Check if the backend is reachable and configured correctly.

        Returns:
            (is_healthy, message) tuple
        """
        ...

    @abstractmethod
    def get_config_fields(self) -> list[dict]:
        """Return config field definitions for the Settings UI.

        Returns:
            List of field dicts with key, label, type, required, default, help
        """
        ...

    def _redact(self, error) -> str:
        """Error text with this backend's own credentials removed (see redact_error)."""
        # A contact email sent as a query parameter (MyMemory ``de=``) is echoed in HTTP errors.
        from urllib.parse import unquote, urlsplit

        secrets = [getattr(self, "api_key", None), getattr(self, "email", None)]
        for config_key in ("url", "base_url", "endpoint", "server_url"):
            value = getattr(self, "config", {}).get(config_key) or getattr(self, config_key, None)
            if isinstance(value, str):
                try:
                    parsed = urlsplit(value)
                except ValueError:
                    continue
                for part in (parsed.username, parsed.password):
                    if part:
                        secrets.extend([part, unquote(part)])
        config = getattr(self, "config", None)
        if isinstance(config, dict):
            secrets += [v for k, v in config.items() if _SECRET_FIELD_RE.search(str(k))]
        return redact_error(error, secrets)

    def get_usage(self) -> dict:
        """Return usage/quota information if available.

        Override in backends that track usage (e.g. DeepL character count).

        Returns:
            Dict with backend-specific usage info (empty by default)
        """
        return {}
