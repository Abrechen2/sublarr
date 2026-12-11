"""Action-log rows for translations (docs/ACTION_LOG.md).

``translate_file`` records the translation it wrote. The wanted search also
calls the file flows (``_translate_external_ass``, ``translate_srt_from_file``)
directly, so those record too, but stay silent inside ``translate_file``:
every translation is recorded exactly once.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

logger = logging.getLogger(__name__)

_INSIDE: ContextVar[bool] = ContextVar("translate_file_records", default=False)


@contextmanager
def inside_translate_file() -> Iterator[None]:
    token = _INSIDE.set(True)
    try:
        yield
    finally:
        _INSIDE.reset(token)


def records_translation(flow):
    """Decorate a file flow ``flow(video_path, ...) -> result`` called outside translate_file."""

    @functools.wraps(flow)
    def wrapper(mkv_path, *args, **kwargs):
        result = flow(mkv_path, *args, **kwargs)
        if not _INSIDE.get():
            record_translation(mkv_path, result)
        return result

    return wrapper


def record_translation(mkv_path, result, *, force: bool = False) -> None:
    """One ``translated``/``retranslated`` row per written translation. Never raises.

    ``force`` means "translate even though a target exists": every retranslate
    path calls translate_file that way, after deleting the old target. Skips,
    failures and a Whisper hand-off wrote no translation and record nothing. The
    output is a new file: no undo reference before versioned backups exist.
    """
    try:
        stats = (result or {}).get("stats") or {}
        output_path = (result or {}).get("output_path")
        if not (result and result.get("success") and output_path and "translated" in stats):
            return
        from services.action_log import record_action
        from services.action_log_undo import subtitle_language

        untranslated = int(stats.get("untranslated") or 0)
        params = {"backend": stats.get("backend_name"), "lines": stats.get("translated")}
        details = {"video_path": mkv_path, "source": stats.get("source")}
        if untranslated:
            params["untranslated"] = untranslated
            events = stats.get("untranslated_events") or []
            details["reason"] = events[0].get("reason") if events else None
            details["events"] = events[:20]
        record_action(
            "retranslated" if force else "translated",
            status="warning" if untranslated else "success",
            file_path=output_path,
            language=subtitle_language(output_path),
            params=params,
            details=details,
        )
    except Exception:  # noqa: BLE001 — logging must never fail a translation
        logger.warning("could not record the translation of %s", mkv_path, exc_info=True)
