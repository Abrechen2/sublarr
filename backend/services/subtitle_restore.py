"""Restore a subtitle sidecar from its single-slot ``.bak`` backup.

Extracted from ``routes.subtitle_processor.undo_process`` so the History
rollback endpoint (``POST /api/v1/history/<id>/rollback``) can share the
exact same swap semantics instead of growing a second, subtly different
implementation.

The contract is the one the undo route has always had: when the active
sidecar still exists, a three-step no-clobber swap flips active and bak so a
second invocation flips them back (no data loss either way). When the
active is gone, the bak is simply renamed into place.
"""

from __future__ import annotations

import logging
import os

from subtitle_filename import bak_path_for, find_existing_bak
from utils.file_revision import file_sha256, linked_sha256, require_content

logger = logging.getLogger(__name__)


class RestoreError(Exception):
    """Restore failed. ``http_status`` maps the failure onto the API response."""

    def __init__(self, message: str, http_status: int = 409):
        super().__init__(message)
        self.http_status = http_status


def mark_restored_safely(path: str) -> None:
    """Record that a restore put ``path`` back: its origin is unknown (see
    ``services.foreign_tracks.sidecars.mark_restored``). Never raises — the
    restore has already happened and must still be reported as done."""
    try:
        from services.foreign_tracks.sidecars import mark_restored

        mark_restored(path)
    except Exception as exc:  # noqa: BLE001 — bookkeeping only
        logger.warning("restore: could not mark %s as restored: %s", path, exc)


def restore_from_bak(abs_path: str) -> dict:
    """Swap ``abs_path`` with its ``.bak`` backup.

    Args:
        abs_path: Absolute path of the active subtitle sidecar to restore.
            Path-safety validation is the caller's job — this function only
            performs filesystem renames.

    Returns:
        ``{"status": "restored", "path": ..., "swapped": bool}`` plus an
        optional ``"warning"`` key when the restore succeeded but the new
        bak could not be written back.

    Raises:
        RestoreError: No backup exists (404) or a rename failed (409).
    """
    from utils.atomic_write import move_no_replace

    # Resolve where the bak actually lives. find_existing_bak checks the
    # canonical hidden location first, then the legacy sibling location
    # so pre-migration backups still restore correctly.
    bak_path = find_existing_bak(abs_path)
    if bak_path is None:
        raise RestoreError("No backup found for this file", http_status=404)

    # Where new baks must land going forward — different from bak_path
    # when we're restoring a legacy sibling-located backup.
    canonical_bak_path = bak_path_for(abs_path)

    try:
        backup_digest = file_sha256(bak_path)
    except OSError as exc:
        raise RestoreError("Cannot verify the backup") from exc

    if not os.path.lexists(abs_path):
        # Active sub gone — simple rename, nothing to swap.
        try:
            move_no_replace(bak_path, abs_path)
        except OSError as e:
            raise RestoreError(f"Could not restore backup: {e}") from e
        mark_restored_safely(abs_path)
        return {"status": "restored", "path": abs_path, "swapped": False}

    # Every name is claimed exclusively, including rollback after a failed swap.
    # The current state waits among the versions: an interrupted swap then leaves
    # it listed, and the next call finds no active file and restores the backup.
    # Step 3 always lands the new bak in the canonical hidden location,
    # even when the source bak was a legacy sibling — every restore
    # opportunistically migrates the layout.
    from services.subtitle_versions import keep_as_version

    try:
        active_digest = file_sha256(abs_path)
        os.makedirs(os.path.dirname(canonical_bak_path), exist_ok=True)
        staged = keep_as_version(abs_path, abs_path)  # step 1: active -> version
    except OSError as e:
        raise RestoreError(f"Could not stage active file: {e}") from e
    try:
        require_content(staged, active_digest)
        require_content(bak_path, backup_digest)
        move_no_replace(bak_path, abs_path)  # step 2: bak -> active
    except OSError as e:
        try:
            move_no_replace(staged, abs_path)  # rollback step 1
        except OSError:
            logger.error(
                "restore: rollback failed, previous file kept as version %s", staged, exc_info=True
            )
        raise RestoreError(f"Could not restore backup: {e}") from e
    mark_restored_safely(abs_path)
    try:
        move_no_replace(staged, canonical_bak_path)  # step 3: version -> canonical bak
    except OSError as e:
        # Active is restored but new bak failed to land. Active state is
        # correct; surface the partial outcome so the caller can decide.
        logger.warning("restore: previous file kept as version %s after swap: %s", staged, e)
        return {"status": "restored", "path": abs_path, "swapped": False, "warning": str(e)}

    return {"status": "restored", "path": abs_path, "swapped": True}


def _keep_version(active_path: str, original_bak: str) -> None:
    """A full or unreadable version store must stop a destructive replacement."""
    from services.subtitle_versions import snapshot_version

    digest = file_sha256(active_path)
    if file_sha256(original_bak) != digest:
        require_content(snapshot_version(active_path), digest)


def replace_sidecar(path: str, data: bytes) -> None:
    """Back up what is at ``path``, then publish ``data`` there.

    Never replaces an unbacked file, including one created while the new one was
    being written. A symlink is replaced itself; the file it points at belongs to
    another folder and stays untouched. Raises ``OSError``, leaving ``path`` alone.
    """
    from utils.atomic_write import atomic_write_bytes

    if os.path.islink(path):
        link = os.readlink(path)
        if os.path.isfile(path):
            _backup_linked(path)
        atomic_write_bytes(path, data, expected_link=link)
        return
    current = file_sha256(path) if os.path.lexists(path) else None
    if current is not None:
        backup_before_replace(path)
    atomic_write_bytes(path, data, replace=current is not None, expected_sha256=current)


def _backup_linked(path: str) -> None:
    """Keep the text behind a link, so that the history rollback still works."""
    from services.subtitle_versions import version_of_link
    from utils.atomic_write import atomic_copyfile

    source, digest = os.path.realpath(path), linked_sha256(path)
    existing = find_existing_bak(path)
    if existing is None:
        bak_path = bak_path_for(path)
        os.makedirs(os.path.dirname(bak_path), exist_ok=True)
        atomic_copyfile(source, bak_path, replace=False, source_sha256=digest)
    elif file_sha256(existing) != digest:
        version_of_link(path, source)


def create_or_get_bak(active_path: str) -> str:
    """Return the single-slot bak for ``active_path``, creating it if absent.

    An existing bak (canonical or legacy location) is returned untouched —
    it holds the *original* text and must never be overwritten (see
    tests/test_processing_bak_is_never_overwritten.py for the incident that
    rule comes from). Until 2026-08 the sync path violated this on every run
    and, worse, did so via ``shutil.copy2`` onto bak files created under an
    older PUID: the content was overwritten, then ``copystat`` raised
    ``[Errno 1] Operation not permitted`` — 53 auto_sync items failed daily
    while corrupting their own undo point.

    Creation is atomic (``atomic_copyfile``) and never opens an existing
    dst for write. Raises ``OSError`` when the bak cannot be created. When
    the slot is taken, the current state is kept as a version instead.
    """
    existing = find_existing_bak(active_path)
    if existing is not None:
        _keep_version(active_path, existing)
        return existing
    bak_path = bak_path_for(active_path)
    os.makedirs(os.path.dirname(bak_path), exist_ok=True)
    from utils.atomic_write import atomic_copyfile

    digest = file_sha256(active_path)
    atomic_copyfile(active_path, bak_path, replace=False, source_sha256=digest)
    logger.info("Backed up %s -> %s", active_path, bak_path)
    return bak_path


def backup_before_replace(active_path: str) -> str | None:
    """Preserve ``active_path`` into the single-slot bak before it is replaced.

    Return the newly created backup, or None for a missing file or an
    existing slot. A failure to preserve the current version raises OSError
    so that downloads and upgrades cannot discard the only copy.
    """
    if not os.path.lexists(active_path):
        return None
    existing = find_existing_bak(active_path)
    if existing is not None:
        _keep_version(active_path, existing)
        return None
    return create_or_get_bak(active_path)
