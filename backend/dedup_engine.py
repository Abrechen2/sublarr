"""Content-hash based subtitle deduplication engine.

Provides SHA-256 hashing of subtitle files, duplicate group detection,
safe batch deletion with keep-at-least-one guard, orphan detection,
and disk space analysis.

All file operations are validated against the configured media_path
for security. Background scanning uses ThreadPoolExecutor for parallelism.
"""

import hashlib
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

from security_utils import is_safe_path
from subtitle_filename import parse_sidecar_of, parse_subtitle_filename
from utils.context_executor import submit_with_run_label

logger = logging.getLogger(__name__)

# Subtitle file extensions to scan. Kept as a dot-prefixed set for the
# many call-sites in this file that compare against ``os.path.splitext``
# results — backend.subtitle_filename.SUBTITLE_EXTS is the canonical
# bare-extension version.
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa"}

# Common media file extensions
MEDIA_EXTENSIONS = {".mkv", ".mp4", ".avi", ".m4v", ".wmv", ".flv", ".webm", ".ts"}


def compute_subtitle_hash(file_path: str) -> dict:
    """Compute SHA-256 content hash for a subtitle file.

    Normalizes content (strip whitespace, normalize line endings) before
    hashing to detect duplicates regardless of line ending differences.

    Args:
        file_path: Absolute path to the subtitle file.

    Returns:
        Dict with file_path, content_hash, file_size, format, language, line_count.

    Raises:
        FileNotFoundError: If file does not exist.
        OSError: If file cannot be read.
    """
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"File not found: {file_path}")

    # Extract language via the shared parser. ``language`` stays None for
    # unparseable filenames (no language slot, alien extensions, etc.) —
    # matches the previous behaviour where the regex simply did not match.
    parsed = parse_subtitle_filename(file_path)
    language = parsed.language if parsed else None

    with open(file_path, "rb") as f:
        raw = f.read()
    # Universal newlines, as the text-mode read this replaced produced.
    content = _text_for_hash(raw, language).replace("\r\n", "\n").replace("\r", "\n")

    # Normalize: strip, replace \r\n with \n
    normalized = content.strip().replace("\r\n", "\n")

    # Compute SHA-256
    content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    # File metadata
    file_size = os.path.getsize(file_path)
    ext = os.path.splitext(file_path)[1].lower()
    format_name = ext.lstrip(".")  # "srt", "ass", "ssa"

    line_count = len(normalized.splitlines())

    return {
        "file_path": file_path,
        "content_hash": content_hash,
        "file_size": file_size,
        "format": format_name,
        "language": language,
        "line_count": line_count,
    }


def _text_for_hash(raw: bytes, language: str | None) -> str:
    """UTF-8 exactly as before (BOM character included, so stored hashes hold).

    Anything else is decoded properly first: read as UTF-8 with replacement, two
    different cp1251 texts of the same shape both became "������ ���" and were
    reported as duplicates.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        from subtitle_encoding import decode_subtitle_bytes

        return decode_subtitle_bytes(raw, language=language)


def compute_content_hash_from_bytes(content: bytes, language: str | None = None) -> str:
    """Compute SHA-256 content hash from in-memory subtitle bytes.

    Applies the same normalization as compute_subtitle_hash() (strip whitespace,
    normalize line endings) so hashes are comparable between the two functions.

    Args:
        content: Raw subtitle file bytes.
        language: The subtitle's language; picks the codepage of non-UTF-8 bytes.

    Returns:
        SHA-256 hex digest string.
    """
    text = _text_for_hash(content, language)
    normalized = text.strip().replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def scan_for_duplicates(media_path: str, socketio=None) -> dict:
    """Scan a media path recursively for duplicate subtitles.

    Walks the directory tree, hashes all subtitle files, stores hashes
    in the database, and identifies duplicate groups.

    Args:
        media_path: Root directory to scan.
        socketio: Optional SocketIO instance for progress events.

    Returns:
        Dict with total_scanned, duplicates_found, groups.
    """
    from db.repositories.cleanup import CleanupRepository

    if not os.path.isdir(media_path):
        return {
            "error": f"Path not found or not a directory: {media_path}",
            "total_scanned": 0,
            "duplicates_found": 0,
            "groups": [],
        }

    # Collect all subtitle file paths
    subtitle_files = []
    for root, _dirs, files in os.walk(media_path):
        for filename in files:
            ext = os.path.splitext(filename)[1].lower()
            if ext in SUBTITLE_EXTENSIONS:
                subtitle_files.append(os.path.join(root, filename))

    total = len(subtitle_files)
    logger.info("Dedup scan: found %d subtitle files in %s", total, media_path)

    if total == 0:
        return {"total_scanned": 0, "duplicates_found": 0, "groups": []}

    # Process files in parallel
    processed = 0
    errors = []
    hash_results = []

    def _process_file(fp):
        """Hash a single file (runs in thread pool)."""
        try:
            return compute_subtitle_hash(fp)
        except Exception as e:
            logger.warning("Failed to hash %s: %s", fp, e)
            return {"error": str(e), "file_path": fp}

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {submit_with_run_label(executor, _process_file, fp): fp for fp in subtitle_files}

        for future in as_completed(futures):
            result = future.result()
            processed += 1

            if "error" in result:
                errors.append(result)
            else:
                hash_results.append(result)

            # Emit progress via WebSocket
            if socketio and processed % 10 == 0:
                socketio.emit(
                    "scan_progress",
                    {
                        "current": processed,
                        "total": total,
                        "percent": round(processed / total * 100, 1),
                    },
                )

    # Final progress emit
    if socketio:
        socketio.emit(
            "scan_progress",
            {
                "current": total,
                "total": total,
                "percent": 100.0,
            },
        )

    # Store hashes in database
    repo = CleanupRepository()
    for hr in hash_results:
        try:
            repo.upsert_hash(
                file_path=hr["file_path"],
                content_hash=hr["content_hash"],
                file_size=hr["file_size"],
                format=hr["format"],
                language=hr["language"],
                line_count=hr["line_count"],
            )
        except Exception as e:
            repo.session.rollback()
            logger.warning("Failed to store hash for %s: %s", hr["file_path"], e)

    # Query duplicate groups
    groups = repo.get_duplicate_groups()

    duplicates_found = sum(g["count"] for g in groups)

    logger.info(
        "Dedup scan complete: %d files scanned, %d duplicates in %d groups, %d errors",
        processed,
        duplicates_found,
        len(groups),
        len(errors),
    )

    return {
        "total_scanned": processed,
        "duplicates_found": duplicates_found,
        "groups": groups,
        "errors": errors if errors else [],
    }


def delete_duplicates(file_paths: list[str], keep_path: str, *, trash=None) -> dict:
    """Safely remove duplicate files, keeping exactly one.

    CRITICAL SAFETY: Refuses to proceed if keep_path is in file_paths
    or if keep_path does not exist.

    The duplicates go into a restorable trash batch (they used to be
    deleted for good). A file the trash cannot keep stays and is reported.

    Args:
        file_paths: List of file paths to delete.
        keep_path: Path to the file that must be kept (safety guard).
        trash: A ``services.trash_actions.TrashBatch`` shared by several
            calls (the caller closes and records it). Without one, this call
            uses its own batch and records one ``duplicates_removed`` row.

    Returns:
        Dict with deleted count, bytes_freed, and any errors.
    """
    from config import get_settings
    from db.repositories.cleanup import CleanupRepository

    media_path = get_settings().media_path

    # Safety guard: keep_path must be inside media_path. Each `fp` in
    # file_paths is gated below — but without this check on keep_path the
    # caller could probe arbitrary paths on the host and learn whether a
    # file exists by reading "keep_path does not exist" vs "in deletion
    # list" from the response. Reject early with the same vocabulary the
    # per-file check uses.
    if not is_safe_path(keep_path, media_path):
        return {
            "deleted": 0,
            "bytes_freed": 0,
            "errors": ["SAFETY: keep_path is outside media_path -- refusing to proceed"],
        }

    # Safety guard: keep_path must NOT be in deletion list
    if keep_path in file_paths:
        return {
            "deleted": 0,
            "bytes_freed": 0,
            "errors": ["SAFETY: keep_path is in the deletion list -- refusing to proceed"],
        }

    # Safety guard: keep_path must exist
    if not os.path.isfile(keep_path):
        return {
            "deleted": 0,
            "bytes_freed": 0,
            "errors": [f"SAFETY: keep_path does not exist: {keep_path}"],
        }

    from services.trash_actions import TrashBatch

    own_batch = trash is None
    if own_batch:
        trash = TrashBatch()

    deleted = 0
    bytes_freed = 0
    errors = []
    deleted_paths = []

    for fp in file_paths:
        try:
            # Containment first: answering "symlink" for a path outside
            # media_path would tell the caller what exists on the host.
            if not is_safe_path(fp, media_path):
                errors.append(f"Skipping path outside media_path: {fp}")
                logger.warning("Dedup deletion refused for path outside media_path: %s", fp)
                continue

            if os.path.islink(fp):
                errors.append(f"Skipping symlink (not deleted for safety): {fp}")
                logger.warning("Skipping symlink during dedup deletion: %s", fp)
                continue

            if not os.path.isfile(fp):
                errors.append(f"File not found: {fp}")
                continue

            file_size = os.path.getsize(fp)
            refusal = trash.move(fp)
            if refusal:
                errors.append(f"Failed to delete {fp}: {refusal}")
                continue
            deleted += 1
            bytes_freed += file_size
            deleted_paths.append(fp)
            logger.info("Trashed duplicate: %s (%d bytes)", fp, file_size)

        except Exception as e:
            errors.append(f"Failed to delete {fp}: {e}")
            logger.error("Failed to delete %s: %s", fp, e)

    if own_batch:
        trash.close()
        if trash.moved:
            trash.record(
                "duplicates_removed",
                summary_key="duplicates_trashed_n",
                details={"kept": keep_path},
            )

    # Remove hashes from DB for deleted files
    if deleted_paths:
        try:
            repo = CleanupRepository()
            repo.delete_hashes_by_paths(deleted_paths)
            repo.log_cleanup(
                action_type="dedup_delete",
                files_processed=len(file_paths),
                files_deleted=deleted,
                bytes_freed=bytes_freed,
                details_json=json.dumps(
                    {
                        "kept": keep_path,
                        "deleted": deleted_paths,
                    }
                ),
            )
        except Exception as e:
            logger.warning("Failed to update DB after deletion: %s", e)

    return {
        "deleted": deleted,
        "bytes_freed": bytes_freed,
        "errors": errors,
    }


def _belongs_to(filename: str, media_bases: set[str]) -> bool:
    """True when a video name that ends in a language code owns ``filename``.

    ``Film.It.hi.srt`` is the Hindi file of ``Film.It.mkv``. Parsed on its own it
    looks like an Italian file of a missing ``Film.mkv``.
    """
    name = filename.lower()
    parts = name.split(".")
    stems = (".".join(parts[:i]) for i in range(1, len(parts) - 1))
    return any(stem in media_bases and parse_sidecar_of(name, stem) for stem in stems)


def scan_orphaned_subtitles(media_path: str) -> list[dict]:
    """Find subtitle files where the parent media file no longer exists.

    A subtitle is orphaned if no media file (.mkv/.mp4/.avi etc.) shares
    its base name in the same directory.

    Args:
        media_path: Root directory to scan.

    Returns:
        List of dicts with path and size for orphaned files.
    """
    if not os.path.isdir(media_path):
        return []

    orphaned = []

    for root, dirs, files in os.walk(media_path):
        # Never descend into the .sublarr trash/backup subtree: those sidecars
        # are already removed and have no matching video by design, so walking
        # them counts every trashed file as an orphan (prod: 27k phantoms).
        # The same goes for batch trash in .sublarr_trash.
        dirs[:] = [d for d in dirs if d not in (".sublarr", ".sublarr_trash")]

        # Build set of media base names in this directory
        media_bases = set()
        for filename in files:
            ext = os.path.splitext(filename)[1].lower()
            if ext in MEDIA_EXTENSIONS:
                # Get base name without extension and language tag
                base = os.path.splitext(filename)[0]
                media_bases.add(base.lower())

        # Check subtitle files against media base names
        for filename in files:
            ext = os.path.splitext(filename)[1].lower()
            if ext not in SUBTITLE_EXTENSIONS:
                continue

            # Strip subtitle extensions, modifier suffixes and language
            # tags to get the underlying media base name.
            #   "Episode.01.en.srt"        -> "Episode.01"
            #   "Episode.01.en.hi.bak.srt" -> "Episode.01"
            parsed_sub = parse_subtitle_filename(filename)
            if parsed_sub is not None:
                base_name = parsed_sub.base
            else:
                # Parse failed — an unrecognised modifier (".de.converted.ass",
                # ".en.closedcaptions.srt") or an odd separator. The old
                # extension-only fallback left the language/modifier tokens in
                # the base, so a VALID sidecar whose video exists was flagged as
                # an orphan (prod: ~6800 false positives vs ~80 real) and
                # execute_orphan_files would delete it. Instead cut the base at
                # the rightmost recognised 2-3 letter language token; with no
                # language token the whole ext-stripped stem is the base
                # (e.g. "orphan.srt" -> "orphan", still a real orphan).
                from config_language_data import _REVERSE_LANGUAGE_TAGS

                stem = os.path.splitext(filename)[0]
                segs = stem.split(".")
                base_name = stem
                for i in range(len(segs) - 1, 0, -1):
                    seg = segs[i].lower()
                    if 2 <= len(seg) <= 3 and seg in _REVERSE_LANGUAGE_TAGS:
                        base_name = ".".join(segs[:i])
                        break

            # Check if any media file matches this base
            if base_name.lower() not in media_bases and not _belongs_to(filename, media_bases):
                full_path = os.path.join(root, filename)
                try:
                    size = os.path.getsize(full_path)
                except OSError:
                    size = 0

                orphaned.append(
                    {
                        "path": full_path,
                        "size": size,
                        "filename": filename,
                        "directory": root,
                    }
                )

    logger.info("Orphan scan: found %d orphaned subtitle files in %s", len(orphaned), media_path)
    return orphaned


def get_disk_space_analysis(media_path: str) -> dict:
    """Get comprehensive disk space analysis for subtitles.

    Combines data from subtitle_hashes table with cleanup_history trends.

    Args:
        media_path: Root media directory (for context, actual data comes from DB).

    Returns:
        Dict with total_files, total_size_bytes, by_format, duplicate stats, trends.
    """
    from db.repositories.cleanup import CleanupRepository

    repo = CleanupRepository()
    return repo.get_disk_stats()
