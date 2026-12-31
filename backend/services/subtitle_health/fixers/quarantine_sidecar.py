"""Non-destructive alternative to trashing: move a sidecar to quarantine."""

from __future__ import annotations

import os

from services.sidecar_trash import move_into_folder
from services.subtitle_health.fixers.common import has_link, read_revision
from services.subtitle_health.raw_io import md5_bytes


def _quarantine_dir(path: str) -> str:
    d = os.path.join(os.path.dirname(path), ".subtitle_health_quarantine")
    os.makedirs(d, exist_ok=True)
    return d


def apply(path: str, *, finding_id=None) -> dict:
    from config import get_settings
    from security_utils import is_safe_path
    from services.subtitle_health import store

    if not is_safe_path(path, getattr(get_settings(), "media_path", "/media")):
        return {"changed": False, "reason": "unsafe path"}

    revision = read_revision(path)
    if revision is None:
        return {"changed": False, "reason": "unsafe or unsupported subtitle"}
    qdir = _quarantine_dir(path)
    if has_link(qdir):
        return {"changed": False, "reason": "unsafe quarantine directory"}
    dest = move_into_folder(path, qdir)
    fix_id = store.record_fix(
        finding_id=finding_id,
        fixer="quarantine_sidecar",
        action="quarantine_sidecar",
        target_path=path,
        trashed_original_path=dest,
        original_hash=md5_bytes(revision.data),
        fixed_hash="",
        reversible=True,
    )
    return {"changed": True, "fix_id": fix_id, "quarantined_path": dest}
