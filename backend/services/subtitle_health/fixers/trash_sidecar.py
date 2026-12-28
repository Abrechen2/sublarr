"""Trash a mislabeled/bogus sidecar and optionally mark its language wanted."""

from __future__ import annotations

import logging

from services.subtitle_health.fixers.common import read_revision, trash_paths
from services.subtitle_health.raw_io import md5_bytes

logger = logging.getLogger(__name__)


def backup_sidecar(path: str) -> str | None:
    """Only explicit trash operations move the original and its metadata."""
    from services.sidecar_trash import trash_sidecar

    paths = trash_paths(path)
    if not paths:
        return None
    trashed, error = trash_sidecar(path, *paths)
    return None if error else trashed


def apply(path: str, *, finding_id=None, mark_wanted: bool = True) -> dict:
    from services.subtitle_health import store

    revision = read_revision(path)
    if revision is None:
        return {"changed": False, "reason": "unsafe or unsupported subtitle"}
    original = revision.data
    trashed = backup_sidecar(path)
    if trashed is None:
        return {"changed": False, "reason": "trash failed"}
    fix_id = store.record_fix(
        finding_id=finding_id,
        fixer="trash_sidecar",
        action="trash_sidecar",
        target_path=path,
        trashed_original_path=trashed,
        original_hash=md5_bytes(original),
        fixed_hash="",
        reversible=True,
    )
    return {"changed": True, "fix_id": fix_id, "trashed_path": trashed, "mark_wanted": mark_wanted}
