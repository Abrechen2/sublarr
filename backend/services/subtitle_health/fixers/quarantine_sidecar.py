"""Non-destructive alternative to trashing: move a sidecar to quarantine."""

from __future__ import annotations

import os
import uuid
from hashlib import sha256

from services.subtitle_health.fixers.common import has_link, read_revision
from services.subtitle_health.raw_io import md5_bytes
from utils.atomic_write import move_no_replace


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
    dest = os.path.join(qdir, os.path.basename(path))
    if os.path.lexists(dest):
        dest = os.path.join(qdir, f"{uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
    # Recorded first: nothing else lists this folder.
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
    if fix_id is None:
        return {"changed": False, "reason": "undo could not be recorded"}
    try:
        move_no_replace(path, dest, expected_sha256=sha256(revision.data).hexdigest())
    except OSError:
        store.withdraw_fix(fix_id)
        raise
    return {"changed": True, "fix_id": fix_id, "quarantined_path": dest}
