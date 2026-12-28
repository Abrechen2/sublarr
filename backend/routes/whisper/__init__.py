"""Whisper routes package: /transcribe, /queue, /jobs, /backends, /config, /stats.

Submodules attach their routes to the shared `bp` Blueprint defined here.
"""

import logging

from flask import Blueprint

bp = Blueprint("whisper", __name__, url_prefix="/api/v1/whisper")
logger = logging.getLogger(__name__)


def _get_queue():
    from whisper.queue import shared_queue

    return shared_queue()


def _reset_queue():
    """Resize the current queue without orphaning submitted jobs."""
    from routes.whisper.config import _stored_number

    _get_queue().set_limit(_stored_number("max_concurrent_whisper"))


def _get_config(key, default=""):
    """Read a config entry with fallback."""
    try:
        from db.config import get_config_entry

        value = get_config_entry(key)
        return value if value is not None else default
    except Exception:
        return default


# Register route submodules — must come after bp is defined.
from routes.whisper import (  # noqa: E402, F401
    backends,
    config,
    jobs,
    stats,
    transcribe,
)
