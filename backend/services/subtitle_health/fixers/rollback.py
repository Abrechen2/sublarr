"""Restore a prior fix from its manifest entry."""

from __future__ import annotations

import logging
import os
import uuid

from services.subtitle_health.fixers.common import has_link, read_revision
from services.subtitle_health.raw_io import md5_bytes
from utils.atomic_write import move_no_replace
from utils.file_revision import file_sha256

logger = logging.getLogger(__name__)


def matches_digest(path: str, digest: str) -> bool:
    """Compare health records to real bytes, streaming large video files."""
    if has_link(path):
        return False
    if len(digest) == 64:
        try:
            return file_sha256(path) == digest
        except OSError:
            return False
    revision = read_revision(path)
    return revision is not None and md5_bytes(revision.data) == digest


def _restore_over_fix(src: str, dst: str, fixed: str, original: str) -> None:
    """Only retire the known fixed bytes, even if a writer races the restore."""
    parked = os.path.join(os.path.dirname(dst), f".rollback-{uuid.uuid4().hex}")
    move_no_replace(dst, parked)
    try:
        if not matches_digest(parked, fixed):
            raise OSError("Fixed file changed during rollback")
        if not matches_digest(src, original):
            raise OSError("Backup changed during rollback")
        move_no_replace(src, dst)
        if not matches_digest(dst, original):
            # Leave a concurrent writer's bytes in place. The parked file
            # stays available for recovery if its path has been occupied.
            raise OSError("Restored file changed during rollback")
    except OSError:
        try:
            move_no_replace(parked, dst)
        except OSError:
            logger.error("Rollback conflict, previous file retained at %s", parked, exc_info=True)
        raise
    try:
        os.unlink(parked)
    except OSError:
        logger.warning("Could not remove retired fix %s", parked, exc_info=True)


def apply(fix_id: int) -> dict:
    from services.subtitle_health import store

    m = store.get_fix(fix_id)
    if not m:
        return {"restored": False, "reason": "fix not found"}
    if not m.get("reversible") or not m.get("trashed_original_path"):
        return {"restored": False, "reason": "not reversible"}
    src = m["trashed_original_path"]
    dst = m["target_path"]
    if has_link(src) or has_link(dst):
        return {"restored": False, "reason": "unsafe restore path"}
    if not os.path.exists(src):
        return {"restored": False, "reason": "backup missing"}
    original = m.get("original_hash")
    if original and not matches_digest(src, original):
        return {"restored": False, "reason": "backup changed"}
    if not original and m["fixer"] == "metadata_correction":
        # Legacy rename records do not identify the file now in the library.
        return {"restored": False, "reason": "unverified rename"}
    fixed = m.get("fixed_hash")
    try:
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        if m["fixer"] == "remux_track":
            from remux.backup_cleanup import restore_backup_file

            if not original or not fixed or not matches_digest(dst, fixed):
                return {"restored": False, "reason": "unverified remux"}
            # Also verify the origin and the two revisions just before
            # publishing, including when restoring across file systems.
            restore_backup_file(src, dst)
        elif os.path.lexists(dst):
            if not original or not fixed or not matches_digest(dst, fixed):
                return {"restored": False, "reason": "target changed"}
            _restore_over_fix(src, dst, fixed, original)
        elif m["fixer"] == "trash_sidecar":
            from services.sidecar_trash import move_pair

            move_pair(src, dst)
        else:
            move_no_replace(src, dst)
    except OSError as exc:
        logger.warning("Could not restore health fix %s: %s", fix_id, exc)
        return {"restored": False, "reason": "restore conflict"}
    if m["fixer"] != "remux_track":
        from services.subtitle_restore import mark_restored_safely

        # The user wants this file here: a flag from before must not trash it again.
        mark_restored_safely(dst)
    fid = m.get("finding_id")
    if fid is not None:
        try:
            from services.subtitle_health import store

            store.mark_finding(fid, "open")
        except Exception:
            logger.debug("Could not mark finding %s as open after the rollback", fid, exc_info=True)
    return {"restored": True, "target_path": dst}
