"""The Ollama model, stored as ``backend.ollama.model``.

There used to be a second setting, ``ollama_model``, that the translation
backend did not read (#92). Old backups and exports still carry it.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_MODEL = "qwen2.5:14b-instruct"
OLLAMA_MODEL_KEY = "backend.ollama.model"
LEGACY_OLLAMA_MODEL_KEY = "ollama_model"


def stored_ollama_model() -> str:
    """The model the user saved for the Ollama backend; "" when none is."""
    from db.config import get_config_entry

    try:
        return (get_config_entry(OLLAMA_MODEL_KEY) or "").strip()
    except Exception as e:
        logger.warning("Could not read the Ollama model: %s", e)
        return ""


def effective_ollama_model() -> str:
    """The model the Ollama backend uses."""
    return stored_ollama_model() or DEFAULT_OLLAMA_MODEL


def adopt_legacy_model(config: dict) -> dict:
    """``config`` from a backup, without the old key.

    Its value becomes the backend model when neither the backup nor the
    install has one.
    """
    if LEGACY_OLLAMA_MODEL_KEY not in config:
        return config
    adopted = {k: v for k, v in config.items() if k != LEGACY_OLLAMA_MODEL_KEY}
    legacy = str(config[LEGACY_OLLAMA_MODEL_KEY] or "").strip()
    if legacy and not adopted.get(OLLAMA_MODEL_KEY) and not stored_ollama_model():
        adopted[OLLAMA_MODEL_KEY] = legacy
    return adopted
