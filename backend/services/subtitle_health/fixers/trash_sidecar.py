"""Trash a mislabeled/bogus sidecar and optionally mark its language wanted."""

from __future__ import annotations

import logging
from hashlib import sha256

from services.subtitle_health.fixers.common import read_revision, trash_paths
from services.subtitle_health.raw_io import md5_bytes

logger = logging.getLogger(__name__)


def backup_sidecar(path: str, expected_sha256: str) -> str | None:
    """Only explicit trash operations move the original and its metadata.

    A batch of its own, so the trash page lists it whatever happens next.
    """
    from services.trash_actions import TrashBatch

    paths = trash_paths(path)
    if not paths:
        return None
    batch = TrashBatch(paths[0])
    batch.move(path, expected_sha256=expected_sha256)
    batch.close()
    return batch.entries[0]["trashed"] if batch.entries else None


def apply(path: str, *, finding_id=None, mark_wanted: bool = True) -> dict:
    from services.subtitle_health import store

    revision = read_revision(path)
    if revision is None:
        return {"changed": False, "reason": "unsafe or unsupported subtitle"}
    original = revision.data
    trashed = backup_sidecar(path, sha256(original).hexdigest())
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
    if fix_id is None:
        # The file is listed in the trash, but the finding would never say so.
        from services.sidecar_trash import move_pair

        move_pair(trashed, path)
        return {"changed": False, "reason": "undo could not be recorded"}
    return {"changed": True, "fix_id": fix_id, "trashed_path": trashed, "mark_wanted": mark_wanted}
