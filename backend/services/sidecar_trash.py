"""Sidecar trash primitives — trash root/batch resolution + move-to-trash.

Moved from ``routes/subtitles/helpers.py`` (``_get_trash_root``,
``_get_batch_dir``, ``_trash_sidecar``) on 2026-07-02 so services (e.g.
``services.subtitle_health.fixers.common``) no longer import from the
routes layer. ``routes/subtitles/helpers.py`` keeps thin delegating shims
under the old names for the routes-side callers and tests.

``write_manifest`` (and the two helpers it derives its labels with) moved
here on 2026-09-30: "Wanted -> Cleanup sidecars" is a service that trashes
sidecars too, and a batch without a manifest never appears in the trash page.
``_read_manifest`` / ``_auto_purge_old_trash`` stay in the routes helper.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from security_utils import is_safe_path
from subtitle_filename import SUBTITLE_EXTS

logger = logging.getLogger(__name__)


def get_trash_root(media_path: str) -> str:
    return os.path.join(media_path, ".sublarr_trash")


def get_batch_dir(media_path: str, batch_id: str) -> str:
    return os.path.join(get_trash_root(media_path), batch_id)


def trash_sidecar(path: str, media_path: str, batch_dir: str) -> tuple[str, str | None]:
    """Move a subtitle file into the trash batch directory.

    Returns (trashed_path_or_original, error_or_None).
    """
    if not is_safe_path(path, media_path):
        return path, "Path outside media directory"
    ext = os.path.splitext(path)[1].lstrip(".").lower()
    if ext not in SUBTITLE_EXTS:
        return path, f"Not a subtitle file: .{ext}"
    if not os.path.exists(path):
        return path, "File not found"

    os.makedirs(batch_dir, exist_ok=True)
    basename = os.path.basename(path)
    trash_path = os.path.join(batch_dir, basename)
    # Resolve name conflicts
    if os.path.exists(trash_path):
        trash_path = os.path.join(batch_dir, f"{uuid.uuid4().hex[:8]}_{basename}")
    try:
        shutil.move(path, trash_path)
    except OSError as exc:
        return path, str(exc)

    # Move .quality.json sidecar too if present
    quality_src = path + ".quality.json"
    if os.path.exists(quality_src):
        try:
            shutil.move(quality_src, trash_path + ".quality.json")
        except OSError:
            pass

    # Remove subtitle_downloads DB entry (best-effort)
    try:
        from db.library import delete_download_record

        delete_download_record(path)
    except Exception as exc:
        logger.debug("Could not remove subtitle_downloads entry for %s: %s", path, exc)

    return trash_path, None


def derive_series_name(path: str) -> str:
    """Derive a human-readable series name from a subtitle file path.

    Walks up the directory tree skipping 'Season N' folders.
    Strips trailing (YEAR) suffix.
    """
    import re as _re

    parts = os.path.normpath(path).split(os.sep)
    # Drop the filename itself, then walk backwards
    for part in reversed(parts[:-1]):
        if _re.match(r"^(season|staffel)\s*\d+$", part, _re.IGNORECASE):
            continue
        if part in ("", ".", ".."):
            continue
        # Strip trailing (YEAR)
        name = _re.sub(r"\s*\(\d{4}\)\s*$", "", part).strip()
        return name
    return ""


def derive_language(files: list[dict]) -> str:
    """Return the most common language code found in the trashed file names."""
    import re as _re
    from collections import Counter

    counts: Counter = Counter()
    for f in files:
        basename = os.path.basename(f.get("original", ""))
        # Match .lang. or .lang.ext patterns, e.g. episode.de.srt -> de
        m = _re.search(r"\.([a-z]{2,3})\.[a-z]+$", basename, _re.IGNORECASE)
        if m:
            counts[m.group(1).lower()] += 1
    return counts.most_common(1)[0][0] if counts else ""


def write_manifest(
    batch_dir: str,
    batch_id: str,
    files: list[dict],
    series_name: str = "",
    language: str = "",
) -> None:
    """Write a manifest.json recording original paths for a trash batch."""
    # Auto-derive context from files if not explicitly provided
    if not series_name and files:
        series_name = derive_series_name(files[0].get("original", ""))
    if not language and files:
        language = derive_language(files)

    manifest = {
        "batch_id": batch_id,
        "created_at": datetime.now(UTC).isoformat(),
        "files": files,  # [{"original": "...", "trashed": "..."}]
        "series_name": series_name,
        "language": language,
    }
    os.makedirs(batch_dir, exist_ok=True)
    manifest_path = os.path.join(batch_dir, "manifest.json")
    # Atomic: a rewrite that fails halfway (disk full) must leave the previous
    # manifest readable, or the batch drops off the trash page with its files.
    from utils.atomic_write import atomic_write_bytes

    atomic_write_bytes(manifest_path, json.dumps(manifest, indent=2).encode("utf-8"))


def trash_batch(
    paths: list[str],
    *,
    log_action: str | None = None,
    summary_key: str | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> list[str]:
    """Move ``paths`` into one restorable trash batch; returns those moved.

    The manifest names a file before it is moved (a batch without one never shows
    on the trash page). A file the trash refuses stays where it is.

    With ``log_action`` the batch is recorded as ONE action-log row (the count in
    ``params.count``, the batch as ``trash_batch`` undo reference).
    """
    from config import get_settings

    media_path = getattr(get_settings(), "media_path", "/media")
    batch_id = uuid.uuid4().hex
    batch_dir = get_batch_dir(media_path, batch_id)
    entries: list[dict] = []
    moved: list[str] = []
    for path in paths:
        if should_stop is not None and should_stop():
            break  # Finalize the manifest and undo action for the files already moved.
        planned = {"original": path, "trashed": os.path.join(batch_dir, os.path.basename(path))}
        try:
            write_manifest(batch_dir, batch_id, [*entries, planned])
        except OSError as exc:
            logger.warning("sidecar trash: no manifest, %s stays: %s", path, exc)
            break
        trashed, error = trash_sidecar(path, media_path, batch_dir)
        if error:
            logger.warning("sidecar trash: could not trash %s: %s", path, error)
            continue
        entries.append({"original": path, "trashed": trashed})
        moved.append(path)
    if entries:
        write_manifest(batch_dir, batch_id, entries)
        if log_action:
            _record_batch(log_action, summary_key, batch_id, moved, len(paths))
    return moved


def read_manifest(batch_dir: str) -> dict | None:
    """The batch's manifest.json, or None when it is missing or unreadable."""
    manifest_path = os.path.join(batch_dir, "manifest.json")
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None


def _unsafe_entry(f: dict, trash_root: str, media_path: str) -> bool:
    trashed, original = f.get("trashed"), f.get("original")
    if not trashed or not original:
        return True
    # The manifest lives inside media_path (potentially a user-writable share)
    # and could be poisoned to make us move arbitrary system files. Both ends
    # of every move must stay inside the trust boundary.
    if not is_safe_path(trashed, trash_root) or not is_safe_path(original, media_path):
        logger.warning(
            "restore: refusing path outside trust boundary (trashed=%s original=%s)",
            trashed,
            original,
        )
        return True
    return False


def batch_blockers(media_path: str, batch_id: str) -> tuple[str, list[str]] | None:
    """Why the batch cannot be restored whole right now, or None when it can.

    Returns ``(reason, paths)``: ``missing`` (no batch or a trashed file is
    gone), ``unsafe`` (a manifest entry points outside the trust boundary) or
    ``occupied`` (a file was saved at an original path since).
    """
    batch_dir = get_batch_dir(media_path, batch_id)
    manifest = read_manifest(batch_dir)
    if manifest is None:
        return "missing", []
    files = manifest.get("files") or []
    if not files:
        return "missing", []
    trash_root = get_trash_root(media_path)
    unsafe = [str(f.get("original")) for f in files if _unsafe_entry(f, trash_root, media_path)]
    if unsafe:
        return "unsafe", unsafe
    missing = [f["original"] for f in files if not os.path.exists(f["trashed"])]
    if missing:
        return "missing", missing
    occupied = [f["original"] for f in files if os.path.lexists(f["original"])]
    if occupied:
        return "occupied", occupied
    return None


def _put_back(moved: list[tuple[str, str]]) -> None:
    """Return files a failed all-or-nothing restore had already moved."""
    from utils.atomic_write import move_no_replace

    for trashed, original in reversed(moved):
        try:
            move_no_replace(original, trashed)
        except OSError:
            logger.error("restore: could not put %s back into the trash", original, exc_info=True)


def restore_batch(media_path: str, batch_id: str, *, all_or_nothing: bool = False) -> dict | None:
    """Move every file of a trash batch back to its original path.

    Never over a subtitle saved since: such a file stays in the trash and
    counts as failed. The batch folder is removed once every file is back.
    With ``all_or_nothing`` one failure moves the files restored so far back
    into the trash, so the library is as it was (the action-log undo).

    Returns ``{"restored", "failed", "paths"}``, or None without a manifest.
    """
    from services.subtitle_restore import mark_restored_safely
    from utils.atomic_write import move_no_replace

    batch_dir = get_batch_dir(media_path, batch_id)
    manifest = read_manifest(batch_dir)
    if manifest is None:
        return None
    trash_root = get_trash_root(media_path)
    moved: list[tuple[str, str]] = []
    failed = 0
    for f in manifest.get("files", []):
        if _unsafe_entry(f, trash_root, media_path):
            failed += 1
            continue
        trashed, original = f["trashed"], f["original"]
        if not os.path.exists(trashed):
            logger.warning("restore: trashed file missing: %s", trashed)
            failed += 1
            continue
        try:
            os.makedirs(os.path.dirname(original), exist_ok=True)
            # Never over a subtitle saved since (a quarantined file's
            # replacement, say): shutil.move replaced it silently, and the
            # batch is deleted once restored. The trashed file stays here.
            move_no_replace(trashed, original)
        except FileExistsError:
            logger.warning("restore: %s exists again, not overwriting it", original)
            failed += 1
            continue
        except OSError as exc:
            logger.warning("restore: failed to move %s -> %s: %s", trashed, original, exc)
            failed += 1
            continue
        moved.append((trashed, original))

    if failed and all_or_nothing:
        _put_back(moved)
        return {"restored": 0, "failed": failed + len(moved), "paths": []}

    for trashed, original in moved:
        # A restored file keeps its old mtime and would otherwise inherit the
        # newest download record's standing (policy B) — its origin is unknown.
        mark_restored_safely(original)
        quality_trashed = trashed + ".quality.json"
        if os.path.exists(quality_trashed) and is_safe_path(quality_trashed, trash_root):
            try:
                move_no_replace(quality_trashed, original + ".quality.json")
            except OSError:
                pass

    if failed == 0:
        try:
            shutil.rmtree(batch_dir)
        except OSError:
            pass
    return {"restored": len(moved), "failed": failed, "paths": [o for _t, o in moved]}


def _record_batch(
    action: str, summary_key: str | None, batch_id: str, moved: list[str], asked: int
) -> None:
    from services.action_log import record_action
    from services.action_log_undo import subtitle_language, trash_batch_undo

    record_action(
        action,
        status="warning" if len(moved) < asked else "success",
        file_path=moved[0],
        language=subtitle_language(moved[0]) if len(moved) == 1 else None,
        summary_key=summary_key,
        params={"count": len(moved)},
        details={"paths": moved[:50], "batch_id": batch_id},
        **trash_batch_undo(batch_id),
    )
