"""Output path detection functions for translated subtitle files."""

import logging
import os

from ass_utils import has_target_language_stream
from config import get_settings

logger = logging.getLogger(__name__)


def get_output_path(mkv_path, fmt="ass"):
    """Get the output path for a translated subtitle file."""
    settings = get_settings()
    base = os.path.splitext(mkv_path)[0]
    return f"{base}.{settings.target_language}.{fmt}"


def get_output_path_for_lang(mkv_path, fmt="ass", target_language=None, modifiers=()):
    """Get the output path for a specific target language.

    ``modifiers`` (``("forced",)``) keep the kind of a translated sidecar in its name.
    """
    if modifiers:
        target_language = ".".join([target_language or get_settings().target_language, *modifiers])
    if not target_language:
        return get_output_path(mkv_path, fmt)
    base = os.path.splitext(mkv_path)[0]
    return f"{base}.{target_language}.{fmt}"


def find_existing_target_file(mkv_path, target_language, fmt):
    """Path of the ``fmt`` sidecar for ``target_language`` that is on disk, or None.

    The canonical name (``.de.srt``) wins; otherwise any alias the language is
    known by (``.ger.srt``, ``.deu.srt``). Older writers used the raw container
    code, and code that only looked for the canonical name treated those files
    as absent — so an upgrade neither scored nor retired them and left a second
    subtitle of the same language behind.
    """
    from services.sidecar_lookup import matching_sidecars

    for path, parsed in matching_sidecars(mkv_path, target_language):
        if not parsed.modifiers and parsed.extension == fmt.lower():
            return path
    return None


def detect_existing_target(mkv_path, probe_data=None):
    """Detect existing target language subtitles (external files and embedded streams).

    Returns:
        str or None: "ass" if target ASS found, "srt" if only target SRT found,
        None if no target language subtitle exists. ASS takes priority over SRT.
    """
    settings = get_settings()
    return detect_existing_target_for_lang(mkv_path, settings.target_language, probe_data)


def detect_existing_target_for_lang(
    mkv_path, target_language, probe_data=None, subtitle_type: str = "full"
):
    """Return the best available subtitle family (ASS/SSA or SRT/VTT).

    The wanted scanner treats styled subtitles as ASS and simple text as SRT.
    Empty or header-only files never count, unreadable ones still do so a
    permissions problem does not cause an endless re-download.
    """
    from services.sidecar_lookup import is_partial, matching_sidecars
    from subtitle_content import has_subtitle_lines

    forced = subtitle_type == "forced"
    has_srt = False
    for path, parsed in matching_sidecars(mkv_path, target_language):
        if is_partial(parsed) != forced or not has_subtitle_lines(path, unreadable=True):
            continue
        if parsed.extension in ("ass", "ssa"):
            return "ass"
        has_srt = True

    if probe_data and not (forced and has_srt):
        embedded = (
            has_target_language_stream(probe_data, target_language, kind="forced")
            if forced
            else has_target_language_stream(probe_data, target_language)
        )
        if embedded == "ass":
            return "ass"
        if embedded == "srt":
            has_srt = True
    return "srt" if has_srt else None


def get_forced_output_path(mkv_path, fmt="ass", target_language=None):
    """Get the output path for a forced/signs subtitle file.

    Follows Plex/Jellyfin/Emby/Kodi standard naming convention:
    {base}.{lang}.forced.{fmt}

    Args:
        mkv_path: Path to the video file.
        fmt: Subtitle format ("ass" or "srt").
        target_language: Target language code. If None, uses config default.

    Returns:
        str: Output path like /path/to/Movie.de.forced.ass
    """
    if not target_language:
        settings = get_settings()
        target_language = settings.target_language
    base = os.path.splitext(mkv_path)[0]
    return f"{base}.{target_language}.forced.{fmt}"
