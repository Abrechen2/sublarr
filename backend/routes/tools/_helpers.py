"""Shared helpers for the tools Blueprint package."""

import os

from security_utils import is_safe_path

SUPPORTED_FORMATS = {"srt", "ass", "ssa", "vtt"}
PYSUBS2_EXT = {"srt": "srt", "ass": "ass", "ssa": "ssa", "vtt": "vtt"}


def _validate_file_path(file_path: str) -> tuple:
    """Validate that file_path exists, is a subtitle, and is under media_path.

    Returns:
        (None, None) if valid, otherwise (error_message, status_code).
        On success returns (None, file_path) -- normalized file_path.
    """
    from config import get_settings, map_path

    if not file_path:
        return ("file_path is required", 400)

    # Apply path mapping so Sonarr-style remote paths resolve to local container paths.
    file_path = map_path(file_path)

    s = get_settings()
    if not is_safe_path(file_path, s.media_path):
        return ("file_path must be under the configured media_path", 403)

    abs_path = os.path.realpath(file_path)

    if not os.path.exists(abs_path):
        return (f"File not found: {file_path}", 404)

    ext = os.path.splitext(abs_path)[1].lower()
    if ext not in (".srt", ".ass", ".ssa"):
        return ("Only .srt, .ass, and .ssa files are supported", 400)

    return (None, abs_path)


def _create_backup(file_path: str) -> str:
    """Back up a file before a tool modifies it; return the backup's path.

    The first change keeps the original in the single-slot ``.bak`` under
    ``.sublarr/backups/`` (never rewritten, so GET /tools/backup still shows
    the original); every later change keeps the state right before it as a
    version (``services.subtitle_versions``). The returned path holds the
    state before THIS change: the ``sub_bak`` reference for the action log.

    Until 2026-12 this wrote ``<base>.bak.<ext>`` next to the file, which
    Plex/Emby/Jellyfin read as a Bashkir track. Existing sibling baks are
    still found and keep their meaning.

    Raises ``OSError`` when no backup could be written; the tool must then
    leave the file alone.
    """
    from services.subtitle_versions import backup_before_change

    bak_path = backup_before_change(file_path)
    if bak_path is None:
        raise OSError(f"Cannot back up missing file: {file_path}")
    return bak_path


def _save_over_backup(subs, file_path: str, bak_path: str) -> None:
    """Write a tool's result whole, and only over what ``bak_path`` holds.

    An edit saved since the backup would be gone without one. Raises ``OSError``.
    """
    from utils.atomic_write import atomic_save_subs
    from utils.file_revision import file_sha256

    atomic_save_subs(subs, file_path, expected_sha256=file_sha256(bak_path))
