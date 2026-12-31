"""Undo references for ``record_action``: what exists TODAY to revert an action.

Each helper returns the ``undo_kind`` / ``undo_ref`` / ``undo_expires_at``
keyword arguments for ``services.action_log.record_action`` (spread them with
``**``), or an empty dict when there is nothing to revert. The expiry is the
time the backing copy is purged by its own retention job, so the history can
say "undo possible until …". Contract: docs/ACTION_LOG.md, "Undo contract".

Never raises: a missing setting or an unreadable backup only costs the undo
reference, not the log row.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

logger = logging.getLogger(__name__)


def _retention_days(setting: str) -> int:
    from config import get_settings

    return int(getattr(get_settings(), setting, 0) or 0)


def _expires(start: datetime, setting: str) -> datetime | None:
    days = _retention_days(setting)
    return start + timedelta(days=days) if days > 0 else None


def sub_bak_undo(bak_path: str | None) -> dict:
    """Subtitle single-slot ``.bak`` (canonical ``.sublarr/backups`` or legacy sibling).

    Purged by ``subtitle_bak_retention_days`` counted from the backup's age
    (``services.subtitle_backups.cleanup_subtitle_baks``). A version keeps the
    mtime of the state it holds, so the age comes from ``backup_created_at``.
    """
    if not bak_path:
        return {}
    try:
        from services.subtitle_backups import backup_created_at

        created = datetime.fromtimestamp(backup_created_at(bak_path), tz=UTC)
        expires = _expires(created, "subtitle_bak_retention_days")
    except Exception as exc:  # noqa: BLE001 — the reference still helps without a date
        logger.debug("action log: no expiry for sub bak %s: %s", bak_path, exc)
        expires = None
    return {"undo_kind": "sub_bak", "undo_ref": bak_path, "undo_expires_at": expires}


def remux_bak_undo(backup_path: str | None) -> dict:
    """Container backup written by ``remux._make_backup``; purged by
    ``remux_backup_retention_days`` counted from the stamp in its name."""
    if not backup_path:
        return {}
    try:
        from remux.backup_cleanup import backup_created_at

        created = datetime.fromtimestamp(backup_created_at(backup_path), tz=UTC)
        expires = _expires(created, "remux_backup_retention_days")
    except Exception as exc:  # noqa: BLE001
        logger.debug("action log: no expiry for remux backup %s: %s", backup_path, exc)
        expires = None
    return {"undo_kind": "remux_bak", "undo_ref": backup_path, "undo_expires_at": expires}


def trash_batch_undo(batch_id: str | None) -> dict:
    """Restorable trash batch (manifest); purged by ``subtitle_trash_retention_days``."""
    if not batch_id:
        return {}
    try:
        expires = _expires(datetime.now(UTC), "subtitle_trash_retention_days")
    except Exception as exc:  # noqa: BLE001
        logger.debug("action log: no expiry for trash batch %s: %s", batch_id, exc)
        expires = None
    return {"undo_kind": "trash_batch", "undo_ref": batch_id, "undo_expires_at": expires}


def sidecar_move_undo(original: str, moved_to: str) -> dict:
    """A sidecar moved to another video's name; undone by moving it back. No deadline."""
    import json

    return {
        "undo_kind": "sidecar_move",
        "undo_ref": json.dumps({"from": original, "to": moved_to}),
        "undo_expires_at": None,
    }


def health_fix_undo(fix_id: int | None) -> dict:
    """A ``subtitle_health_fixes`` row; its rollback has no deadline of its own."""
    if fix_id is None:
        return {}
    return {"undo_kind": "health_fix", "undo_ref": str(fix_id), "undo_expires_at": None}


def record_sidecar_change(
    action: str,
    path: str,
    bak_path: str | None = None,
    **kwargs,
) -> int | None:
    """Record a change to one subtitle sidecar, reversible through its ``.bak``.

    Fills ``language`` from the file name and the ``sub_bak`` undo reference
    from ``bak_path``; ``kwargs`` go to ``record_action`` unchanged. Never raises.
    """
    from services.action_log import record_action

    kwargs.setdefault("language", subtitle_language(path))
    return record_action(action, file_path=path, **{**sub_bak_undo(bak_path), **kwargs})


def subtitle_language(path: str | None) -> str | None:
    """The language code in a sidecar name (``ep.de.hi.ass`` -> ``de``), if any."""
    if not path:
        return None
    try:
        from subtitle_filename import parse_subtitle_filename

        parsed = parse_subtitle_filename(path)
        return parsed.language if parsed else None
    except Exception:  # noqa: BLE001
        return None
