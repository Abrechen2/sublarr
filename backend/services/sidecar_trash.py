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

A batch names a file, with its final trash name and digest, before the file
moves: the first one in ``manifest.json``, every further one appended to
``planned.jsonl`` (rewriting a growing manifest per file is quadratic on a big
run). ``read_manifest`` merges both, and closing the batch writes one complete
``manifest.json``. So a crash at any step leaves a file in its place or listed.
An entry whose file never moved, or is back already, is skipped by everyone
(``open_entries``). Batches are filled through ``services.trash_actions.TrashBatch``.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from security_utils import is_safe_path
from subtitle_filename import SUBTITLE_EXTS, parse_subtitle_filename
from utils.atomic_write import move_no_replace
from utils.file_revision import file_sha256, regular_stat
from utils.move_journal import fsync_dir

logger = logging.getLogger(__name__)


def get_trash_root(media_path: str) -> str:
    return os.path.join(media_path, ".sublarr_trash")


def get_batch_dir(media_path: str, batch_id: str) -> str:
    return os.path.join(get_trash_root(media_path), batch_id)


_QUALITY = ".quality.json"
_MANIFEST = "manifest.json"
_PLANNED = "planned.jsonl"


def move_pair(source: str, dest: str, *, expected_sha256: str | None = None) -> None:
    """Move a subtitle and its optional metadata without clobbering either destination.

    Metadata already at the destination belongs to another subtitle, so it
    counts as occupied even when this one brings none: its scores would be shown
    for the wrong lines.
    """
    if os.path.lexists(dest + _QUALITY):
        raise FileExistsError(errno.EEXIST, "Subtitle metadata exists", dest + _QUALITY)
    quality = source + _QUALITY
    companions = ((quality, dest + _QUALITY),) if os.path.lexists(quality) else ()
    move_no_replace(source, dest, expected_sha256=expected_sha256, companions=companions)


def move_into_folder(path: str, folder: str, *, with_quality: bool = False) -> str:
    """Keep distinct files even when concurrent cleanup jobs trash the same basename."""
    os.makedirs(folder, exist_ok=True)
    name = os.path.basename(path)
    dest = os.path.join(folder, name)
    move = move_pair if with_quality else move_no_replace
    try:
        move(path, dest)
    except FileExistsError:
        dest = os.path.join(folder, f"{uuid.uuid4().hex[:8]}_{name}")
        move(path, dest)
    return dest


def trash_refusal(path: str, media_path: str, batch_dir: str) -> str | None:
    """Why the trash page could not restore ``path`` from ``batch_dir``, or None."""
    if (
        not is_safe_path(path, media_path)
        or not is_safe_path(batch_dir, media_path)
        or os.path.islink(batch_dir)
        or os.path.islink(os.path.dirname(batch_dir))
    ):
        return "Path outside media directory"
    ext = os.path.splitext(path)[1].lstrip(".").lower()
    if ext not in SUBTITLE_EXTS:
        return f"Not a subtitle file: .{ext}"
    if not os.path.exists(path):
        return "File not found"
    return None


def trash_sidecar(
    path: str,
    media_path: str,
    batch_dir: str,
    name: str | None = None,
    expected_sha256: str | None = None,
) -> tuple[str, str | None]:
    """Move a subtitle file into the trash batch directory.

    With ``name`` it gets exactly that name, the one its manifest entry already
    holds; otherwise a free one. Returns (trashed_path_or_original, error_or_None).
    """
    refusal = trash_refusal(path, media_path, batch_dir)
    if refusal:
        return path, refusal

    try:
        if name is None:
            trash_path = move_into_folder(path, batch_dir, with_quality=True)
        else:
            os.makedirs(batch_dir, exist_ok=True)
            trash_path = os.path.join(batch_dir, name)
            move_pair(path, trash_path, expected_sha256=expected_sha256)
    except OSError as exc:
        return path, str(exc)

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
    """Return the most common language of the trashed files, '' when none names one."""
    from collections import Counter

    parsed = (parse_subtitle_filename(f.get("original", "")) for f in files)
    counts = Counter(p.language for p in parsed if p is not None)
    return counts.most_common(1)[0][0] if counts else ""


def _with_digest(entry: dict, batch_dir: str) -> dict:
    """Only newly moved files need a digest. A planned entry may not exist yet."""
    path = entry["trashed"]
    if "sha256" in entry or not os.path.lexists(path):
        return entry
    if not is_safe_path(path, batch_dir):
        raise OSError("Unsafe trash entry")
    return {**entry, "sha256": file_sha256(path)}


def write_manifest(
    batch_dir: str,
    batch_id: str,
    files: list[dict],
    series_name: str = "",
    language: str = "",
    created_at: str | None = None,
) -> None:
    """Write a manifest.json recording original paths for a trash batch.

    Pass the batch's ``created_at`` when rewriting: its retention counts from there.
    """
    # Auto-derive context from files if not explicitly provided
    if not series_name and files:
        series_name = derive_series_name(files[0].get("original", ""))
    if not language and files:
        language = derive_language(files)

    if os.path.islink(batch_dir) or os.path.islink(os.path.dirname(batch_dir)):
        raise OSError("Unsafe trash directory")
    manifest = {
        "batch_id": batch_id,
        "created_at": created_at or datetime.now(UTC).isoformat(),
        "files": [_with_digest(f, batch_dir) for f in files],
        "series_name": series_name,
        "language": language,
    }
    os.makedirs(batch_dir, exist_ok=True)
    manifest_path = os.path.join(batch_dir, _MANIFEST)
    # Atomic: a rewrite that fails halfway (disk full) must leave the previous
    # manifest readable, or the batch drops off the trash page with its files.
    from utils.atomic_write import atomic_write_bytes

    atomic_write_bytes(manifest_path, json.dumps(manifest, indent=2).encode("utf-8"))
    # A power loss must not take the manifest's name but keep the moves.
    fsync_dir(batch_dir)
    # Everything planned is in the manifest now, or was dropped on purpose.
    try:
        os.unlink(os.path.join(batch_dir, _PLANNED))
    except FileNotFoundError:
        pass
    except OSError as exc:  # its entries without a file are skipped anyway
        logger.warning("Trash batch %s keeps its plan file: %s", batch_id, exc)


def plan_entry(batch_dir: str, entry: dict) -> None:
    """Durably add one entry to a batch that has a manifest, before its file moves."""
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(os.path.join(batch_dir, _PLANNED), flags, 0o644), "ab") as fh:
        # The leading newline ends a line an earlier failed write (disk full) left open.
        fh.write(b"\n" + json.dumps(entry).encode("utf-8") + b"\n")
        fh.flush()
        os.fsync(fh.fileno())
    fsync_dir(batch_dir)


def trash_batch(
    paths: list[str],
    *,
    log_action: str | None = None,
    summary_key: str | None = None,
    should_stop: Callable[[], bool] | None = None,
    expected_sha256: dict[str, str] | None = None,
) -> list[str]:
    """Move ``paths`` into one restorable trash batch; returns those moved.

    The manifest names a file before it is moved (a batch without one never shows
    on the trash page). A file the trash refuses stays where it is.

    With ``log_action`` the batch is recorded as ONE action-log row (the count in
    ``params.count``, the batch as ``trash_batch`` undo reference).
    """
    from config import get_settings
    from services.trash_actions import TrashBatch

    batch = TrashBatch(getattr(get_settings(), "media_path", "/media"))
    for path in paths:
        if should_stop is not None and should_stop():
            break  # Finalize the manifest and undo action for the files already moved.
        if not batch.accepts(path):
            continue
        expected = None
        if expected_sha256 is not None:
            expected = expected_sha256.get(path)
            if not expected:
                continue
        batch.move(path, expected_sha256=expected)
    batch.close()
    if batch.moved and log_action:
        _record_batch(log_action, summary_key, batch.batch_id, batch.moved, len(paths))
    return batch.moved


def drop_empty_batch(batch_dir: str) -> None:
    """Clean up only our manifest. Never recursively delete other files in a batch."""
    if os.path.islink(batch_dir) or os.path.islink(os.path.dirname(batch_dir)):
        return
    try:
        for name in (_PLANNED, _MANIFEST):
            own = os.path.join(batch_dir, name)
            if os.path.isfile(own) and not os.path.islink(own):
                os.remove(own)
        os.rmdir(batch_dir)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("Trash batch retained at %s: %s", batch_dir, exc)


def _is_entry(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("trashed"), str)
        and isinstance(entry.get("original"), str)
        and ("sha256" not in entry or isinstance(entry["sha256"], str))
    )


def _planned_entries(batch_dir: str) -> list[dict]:
    """Entries a batch that was never closed still holds in its plan file."""
    path = os.path.join(batch_dir, _PLANNED)
    try:
        regular_stat(path)
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("Trash batch %s: unreadable plan file: %s", batch_dir, exc)
        return []
    entries = []
    for line in filter(None, lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # torn by a crash or a full disk: that file never moved
        if _is_entry(entry):
            entries.append(entry)
    return entries


def read_manifest(batch_dir: str) -> dict | None:
    """The batch's manifest.json, or None when it is missing or unreadable."""
    if os.path.islink(batch_dir) or os.path.islink(os.path.dirname(batch_dir)):
        return None
    manifest_path = os.path.join(batch_dir, _MANIFEST)
    try:
        regular_stat(manifest_path)
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        return None
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list) or not all(_is_entry(entry) for entry in files):
        return None
    listed = {entry["trashed"] for entry in files}
    planned = [e for e in _planned_entries(batch_dir) if e["trashed"] not in listed]
    return {**manifest, "files": [*files, *planned]} if planned else manifest


def open_entries(manifest: dict) -> list[dict]:
    """The entries whose file is in the trash right now."""
    return [f for f in manifest.get("files") or [] if os.path.lexists(f["trashed"])]


def _in_place(entry: dict) -> bool:
    """The entry's file never left, or an interrupted restore brought it back already."""
    if os.path.lexists(entry["trashed"]) or "sha256" not in entry:
        return False
    try:
        return file_sha256(entry["original"]) == entry["sha256"]
    except OSError:
        return False


def _unsafe_entry(f: dict, batch_dir: str, media_path: str) -> bool:
    trashed, original = f.get("trashed"), f.get("original")
    if (
        not trashed
        or not original
        or os.path.islink(trashed)
        or os.path.splitext(original)[1].lstrip(".").lower() not in SUBTITLE_EXTS
        or os.path.splitext(trashed)[1].lower() != os.path.splitext(original)[1].lower()
    ):
        return True
    # The manifest lives inside media_path (potentially a user-writable share)
    # and could be poisoned to make us move arbitrary system files. Both ends
    # of every move must stay inside the trust boundary.
    if not is_safe_path(trashed, batch_dir) or not is_safe_path(original, media_path):
        logger.warning(
            "restore: refusing path outside trust boundary (trashed=%s original=%s)",
            trashed,
            original,
        )
        return True
    return False


def _modified(entry: dict) -> bool:
    # Old manifests had no checksum. Restore them only to a free name as before.
    if "sha256" not in entry:
        return False
    try:
        return file_sha256(entry["trashed"]) != entry["sha256"]
    except OSError:
        return True


def _occupied(entry: dict) -> bool:
    return os.path.lexists(entry["original"]) or os.path.lexists(entry["original"] + _QUALITY)


def batch_blockers(media_path: str, batch_id: str) -> tuple[str, list[str]] | None:
    """Why the batch cannot be restored whole right now, or None when it can.

    Returns ``(reason, paths)``: ``missing`` (no batch or a trashed file is
    gone), ``unsafe`` (a manifest entry points outside the trust boundary),
    ``changed`` (a backup has been edited) or ``occupied`` (a file was saved since).
    """
    batch_dir = get_batch_dir(media_path, batch_id)
    manifest = read_manifest(batch_dir)
    if manifest is None:
        return "missing", []
    files = manifest.get("files") or []
    if not files:
        return "missing", []
    unsafe = [str(f.get("original")) for f in files if _unsafe_entry(f, batch_dir, media_path)]
    if unsafe:
        return "unsafe", unsafe
    # What an interrupted restore already brought back does not block the rest.
    files = [f for f in files if not _in_place(f)]
    missing = [f["original"] for f in files if not os.path.exists(f["trashed"])]
    if missing:
        return "missing", missing
    changed = [f["original"] for f in files if _modified(f)]
    if changed:
        return "changed", changed
    occupied = [f["original"] for f in files if _occupied(f)]
    if occupied:
        return "occupied", occupied
    return None


def _put_back(moved: list[tuple[str, str, str | None]]) -> None:
    """Return files a failed all-or-nothing restore had already moved."""
    for trashed, original, digest in reversed(moved):
        try:
            move_pair(original, trashed, expected_sha256=digest)
        except OSError:
            logger.error("restore: could not put %s back into the trash", original, exc_info=True)


def restore_batch(
    media_path: str, batch_id: str, *, all_or_nothing: bool = False, keep_record: bool = False
) -> dict | None:
    """Move every file of a trash batch back to its original path.

    Never over a subtitle saved since: such a file stays in the trash and
    counts as failed. The manifest then lists only what is still there, with
    its old date. The batch folder is removed once every file is back
    (``keep_record``: later, by the caller, through ``drop_empty_batch``).
    With ``all_or_nothing`` one failure moves the files restored so far back
    into the trash, so the library is as it was (the action-log undo).

    Returns ``{"restored", "failed", "paths"}``, or None without a manifest.
    """
    from services.subtitle_restore import mark_restored_safely

    batch_dir = get_batch_dir(media_path, batch_id)
    manifest = read_manifest(batch_dir)
    if manifest is None:
        return None
    moved: list[tuple[str, str, str | None]] = []
    already: list[str] = []
    remaining: list[dict] = []
    for f in manifest.get("files", []):
        if _unsafe_entry(f, batch_dir, media_path):
            remaining.append(f)
            continue
        trashed, original = f["trashed"], f["original"]
        if _in_place(f):
            already.append(original)
            continue
        if not os.path.exists(trashed):
            logger.warning("restore: trashed file missing: %s", trashed)
            remaining.append(f)
            continue
        try:
            os.makedirs(os.path.dirname(original), exist_ok=True)
            # Never over a subtitle saved since (a quarantined file's
            # replacement, say): shutil.move replaced it silently, and the
            # batch is deleted once restored. The trashed file stays here.
            move_pair(trashed, original, expected_sha256=f.get("sha256"))
        except FileExistsError:
            logger.warning("restore: %s exists again, not overwriting it", original)
            remaining.append(f)
            continue
        except OSError as exc:
            logger.warning("restore: failed to move %s -> %s: %s", trashed, original, exc)
            remaining.append(f)
            continue
        moved.append((trashed, original, f.get("sha256")))

    failed = len(remaining)
    if failed and all_or_nothing:
        _put_back(moved)
        return {"restored": 0, "failed": failed + len(moved), "paths": []}

    for original in [*already, *(o for _t, o, _d in moved)]:
        # A restored file keeps its old mtime and would otherwise inherit the
        # newest download record's standing (policy B) — its origin is unknown.
        mark_restored_safely(original)

    if not any(os.path.lexists(f["trashed"]) for f in remaining):
        if not keep_record:
            drop_empty_batch(batch_dir)
    elif moved or already:
        _shrink_manifest(batch_dir, batch_id, manifest, remaining)
    return {"restored": len(moved), "failed": failed, "paths": [o for _t, o, _d in moved]}


def _shrink_manifest(batch_dir: str, batch_id: str, manifest: dict, remaining: list[dict]) -> None:
    """List only what a partial restore left; the retention keeps counting from the old date."""
    try:
        write_manifest(
            batch_dir,
            batch_id,
            remaining,
            series_name=str(manifest.get("series_name") or ""),
            language=str(manifest.get("language") or ""),
            created_at=manifest.get("created_at"),
        )
    except OSError as exc:
        # The old manifest stays; its entries without a file are skipped.
        logger.warning("restore: could not shorten the manifest of %s: %s", batch_id, exc)


def rescue_parked(parked: str, original: str, beside: Sequence[tuple[str, str]] = ()) -> None:
    """Make a file reachable whose own place was taken while it was being moved.

    It was parked under a hidden name when the process died or a move failed,
    and another program has saved a file at ``original`` since. It gets a trash
    batch of its own; outside the primary media folder, which the trash page does
    not cover, it becomes an earlier version of the subtitle there. ``beside`` are
    ``(path now, original path)`` of its metadata, which goes with it: the scores
    describe these lines, not the ones saved since.
    """
    from config import get_settings

    media_path = getattr(get_settings(), "media_path", "/media")
    if os.path.splitext(original)[1].lstrip(".").lower() not in SUBTITLE_EXTS:
        logger.error("%s is taken; its previous file is kept at %s", original, parked)
        return
    if not is_safe_path(original, media_path):
        from services.subtitle_versions import keep_as_version

        logger.warning(
            "%s is taken; kept as version %s", original, keep_as_version(parked, original)
        )
        for path, _home in beside:  # versions carry no scores
            os.unlink(path)
        return
    batch_id = uuid.uuid4().hex
    batch_dir = get_batch_dir(media_path, batch_id)
    trashed = os.path.join(batch_dir, os.path.basename(original))
    entry = {"original": original, "trashed": trashed, "sha256": file_sha256(parked)}
    write_manifest(batch_dir, batch_id, [entry])
    companions = tuple((path, trashed + home.removeprefix(original)) for path, home in beside)
    move_no_replace(parked, trashed, companions=companions)
    logger.warning("%s is taken; its previous file is in trash batch %s", original, batch_id)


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
