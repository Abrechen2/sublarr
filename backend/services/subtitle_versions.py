"""Versioned subtitle backups: the state right before each change, in a small ring.

The single-slot ``.bak`` (``.sublarr/backups/<name>.bak.<ext>``) holds the state
before Sublarr first changed a sidecar and is never rewritten. Undoing a later
change with it jumped back to that oldest state. Each later change now keeps
the state right before it as a version in ``.sublarr/backups/versions/``; the
newest :data:`MAX_SUBTITLE_VERSIONS` per sidecar are kept, older ones are
removed once the change that took a new one is recorded. The action log stores the backup a change
took as its ``sub_bak`` reference (docs/ACTION_LOG.md).

Safety rules:

* A backup is checked for free space first and written atomically; a failure
  raises ``OSError`` and leaves the sidecar and the existing backups alone.
* A version keeps the mtime of the state it holds, so a restored file matches
  the fingerprint the earlier action recorded and that action stays undoable.
* A restore first keeps the current state as a version, so it loses nothing.
"""

from __future__ import annotations

import errno
import logging
import os
import shutil
from datetime import UTC, datetime, timedelta

from subtitle_filename import (
    VERSION_STAMP_FORMAT,
    active_path_for_version,
    bak_path_for,
    find_existing_bak,
    parse_version_name,
    version_dir_for,
    version_path_for,
)
from utils.file_revision import file_sha256, regular_stat, require_content

logger = logging.getLogger(__name__)

# Earlier states kept per sidecar, besides the single-slot original.
MAX_SUBTITLE_VERSIONS = 3
# Free space a backup must leave on its drive.
BACKUP_FREE_SPACE_MARGIN = 64 * 1024 * 1024


def _free_bytes(path: str) -> int:
    probe = path
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return shutil.disk_usage(probe or ".").free


def ensure_space(directory: str, needed: int) -> None:
    """Raise ``OSError(ENOSPC)`` unless ``needed`` bytes fit with the margin."""
    free = _free_bytes(directory)
    if free < needed + BACKUP_FREE_SPACE_MARGIN:
        raise OSError(
            errno.ENOSPC,
            f"not enough free space for a backup ({free} bytes free, {needed} needed)",
            directory,
        )


def list_versions(active_path: str) -> list[str]:
    """Versions of ``active_path``, newest first."""
    directory = version_dir_for(active_path)
    name = os.path.basename(active_path)
    try:
        entries = os.listdir(directory)
    except OSError:
        return []
    found = []
    for entry in entries:
        path = os.path.join(directory, entry)
        parsed = parse_version_name(path)
        if parsed is not None and parsed[0] == name and os.path.isfile(path):
            found.append((parsed[1], path))
    return [path for _stamp, path in sorted(found, reverse=True)]


def version_created_at(path: str) -> float | None:
    """When a version was taken (its stamp), or None when ``path`` is none."""
    parsed = parse_version_name(path)
    if parsed is None:
        return None
    try:
        stamp = datetime.strptime(parsed[1], VERSION_STAMP_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None
    return stamp.timestamp()


def _same_content(a: str, b: str) -> bool:
    try:
        # filecmp caches even deep comparisons by size and mtime.
        return file_sha256(a) == file_sha256(b)
    except OSError:
        return False


def _new_version_path(active_path: str) -> str:
    """A version path stamped now, later than every existing one (the ring
    orders by stamp, and a clock step back must not make a new state 'old')."""
    stamp = datetime.now(UTC)
    newest = list_versions(active_path)
    if newest:
        last = parse_version_name(newest[0])
        last_dt = datetime.strptime(last[1], VERSION_STAMP_FORMAT).replace(tzinfo=UTC)
        if stamp <= last_dt:
            stamp = last_dt + timedelta(microseconds=1)
    return version_path_for(active_path, stamp.strftime(VERSION_STAMP_FORMAT))


def _copy_backup(
    src: str, dst: str, *, replacing: str | None = None, source_digest: str | None = None
) -> None:
    """Atomic copy of ``src`` to ``dst`` that keeps ``src``'s mtime."""
    from utils.atomic_write import atomic_copyfile

    st = regular_stat(src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    ensure_space(os.path.dirname(dst), st.st_size)
    atomic_copyfile(
        src,
        dst,
        replace=replacing is not None,
        expected_sha256=replacing,
        source_sha256=source_digest or file_sha256(src),
    )
    try:
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    except OSError as exc:  # the copy is good; only the undo chain loses its mtime
        logger.warning("versions: could not keep the mtime on %s: %s", dst, exc)


def prune_versions(
    active_path: str,
    keep: tuple[str, ...] = (),
    *,
    limit: int | None = None,
    spend: str | None = None,
) -> list[str]:
    """Remove versions beyond the ring size (never one named in ``keep``).

    The oldest go first. ``spend`` names one to give up before any other: a
    version just restored is the active file now, while the older ones are what
    the next undo steps back to.
    """
    removed = []
    versions = list_versions(active_path)
    excess = len(versions) - (MAX_SUBTITLE_VERSIONS if limit is None else limit)
    keep_norm = {os.path.normpath(p) for p in keep}
    oldest_first = versions[::-1]
    if spend is not None:
        oldest_first.sort(key=lambda p: os.path.normpath(p) != os.path.normpath(spend))
    for path in oldest_first[: max(0, excess)]:
        if os.path.normpath(path) in keep_norm:
            continue
        try:
            os.remove(path)
            removed.append(path)
        except OSError as exc:
            logger.warning("versions: could not remove old version %s: %s", path, exc)
    return removed


def prune_after_change(backup_path: str) -> None:
    """Shrink the ring once the change that took ``backup_path`` is done and recorded."""
    active = active_path_for_version(backup_path)
    if active is not None:
        prune_versions(active, keep=(backup_path,))


def snapshot_version(active_path: str, *, bounded: bool = True) -> str:
    """Keep the current state of ``active_path`` as a version; return its path.

    When the newest version already holds this content, that one is returned
    and nothing is written (a repeated call does not push older states out).
    Raises ``OSError`` when the version cannot be written.

    The change this protects has not happened yet and may fail, so the version it
    would push out stays for now (``prune_after_change``). ``bounded`` removes what
    lies beyond that one, left by writers that record nothing.
    """
    versions = list_versions(active_path)
    if versions and _same_content(versions[0], active_path):
        return versions[0]
    path = _new_version_path(active_path)
    _copy_backup(active_path, path)
    logger.info("versions: kept %s as %s", active_path, path)
    if bounded:
        prune_versions(active_path, keep=(path,), limit=MAX_SUBTITLE_VERSIONS + 1)
    return path


def keep_as_version(source: str, active_path: str) -> str:
    """Move ``source``, an earlier state of ``active_path``, into its versions."""
    from utils.atomic_write import move_no_replace

    path = _new_version_path(active_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    move_no_replace(source, path)
    return path


def version_of_link(active_path: str, source: str) -> None:
    """Keep the file behind a symlinked sidecar as a version of ``active_path``."""
    versions = list_versions(active_path)
    if versions and _same_content(versions[0], source):
        return
    path = _new_version_path(active_path)
    _copy_backup(source, path)
    prune_versions(active_path, keep=(path,), limit=MAX_SUBTITLE_VERSIONS + 1)


def backup_before_change(active_path: str, *, versions_only: bool = False) -> str | None:
    """Back up ``active_path`` before it is changed; return the backup's path.

    The returned path holds the state right before the change: the new
    single-slot original on the first change, else a version. It is the
    ``sub_bak`` reference for the action-log row. With ``versions_only`` the
    single slot is left alone (files whose original slot cannot restore,
    such as combined sidecars). Returns None when the file does not exist.
    Raises ``OSError`` when no backup could be written; the caller must then
    leave the file as it is.
    """
    if not os.path.isfile(active_path):
        return None
    if not versions_only:
        existing = find_existing_bak(active_path)
        if existing is None:
            target = bak_path_for(active_path)
            ensure_space(os.path.dirname(target), os.path.getsize(active_path))
            from services.subtitle_restore import create_or_get_bak

            return create_or_get_bak(active_path)
        if _same_content(existing, active_path):
            return existing
    return snapshot_version(active_path)


def snapshot_quietly(active_path: str) -> str | None:
    """:func:`snapshot_version` that logs a failure instead of raising."""
    try:
        if not os.path.isfile(active_path):
            return None
        return snapshot_version(active_path)
    except OSError as exc:
        logger.warning("versions: could not keep a version of %s: %s", active_path, exc)
        return None


def latest_backup(active_path: str) -> str | None:
    """The backup holding the state right before the latest change.

    The newest version, else the single-slot (canonical or legacy) ``.bak``.
    """
    versions = list_versions(active_path)
    return versions[0] if versions else find_existing_bak(active_path)


def restore_version(active_path: str, version_path: str) -> dict:
    """Put ``version_path`` back at ``active_path``.

    The current state is kept as a version first, so nothing is lost. The
    write is atomic: on any failure the file and its versions stay as they were.
    Afterwards the restored version is the first to leave a full ring: an older
    one may be what the next undo needs. Raises ``RestoreError`` (404 when the
    version is gone, 409 otherwise).
    """
    from services.subtitle_restore import RestoreError, mark_restored_safely

    if not os.path.isfile(version_path):
        raise RestoreError("The backup version no longer exists", http_status=404)
    before = list_versions(active_path)
    current = replacing = None
    try:
        source_digest = file_sha256(version_path)
        if os.path.lexists(active_path):
            replacing = file_sha256(active_path)
            if source_digest == replacing:
                return {"status": "restored", "path": active_path, "swapped": False}
            current = snapshot_version(active_path, bounded=False)
            require_content(current, replacing)
        directory = os.path.dirname(active_path)
        ensure_space(directory, os.path.getsize(version_path))
        _copy_backup(version_path, active_path, replacing=replacing, source_digest=source_digest)
    except OSError as exc:
        logger.warning("versions: restore of %s failed: %s", active_path, exc)
        if current is not None and current not in before and _same_content(current, active_path):
            # Nothing was replaced: our extra copy would push out a real version later.
            try:
                os.remove(current)
            except OSError as rm_exc:
                logger.warning("versions: could not remove %s: %s", current, rm_exc)
        raise RestoreError(f"Could not restore backup: {exc}") from exc
    mark_restored_safely(active_path)
    prune_versions(active_path, limit=max(MAX_SUBTITLE_VERSIONS, len(before)), spend=version_path)
    logger.info("versions: restored %s from %s", active_path, version_path)
    return {"status": "restored", "path": active_path, "swapped": False}


def sub_bak_undo(backup_path: str | None) -> dict:
    """``record_action`` undo arguments for a subtitle backup, or {}.

    Expires when ``subtitle_bak_retention_days`` purges it, counted from when
    the backup was made (a version's stamp, not its kept mtime).
    """
    if not backup_path:
        return {}
    from config import get_settings
    from services.subtitle_backups import backup_created_at

    expires = None
    try:
        days = int(getattr(get_settings(), "subtitle_bak_retention_days", 0) or 0)
        if days > 0:
            created = datetime.fromtimestamp(backup_created_at(backup_path), tz=UTC)
            expires = created + timedelta(days=days)
    except (OSError, ValueError, TypeError) as exc:
        logger.debug("versions: no expiry for %s: %s", backup_path, exc)
    return {"undo_kind": "sub_bak", "undo_ref": backup_path, "undo_expires_at": expires}
