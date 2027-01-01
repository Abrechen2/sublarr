"""Translate one chosen subtitle file instead of the best source of a video.

The pipeline in ``translator.core`` takes a video. Given a sidecar it used to
treat the file name as the video name: ``Film.en.forced.srt`` became
``Film.en.forced.de.srt``, a name no subtitle list reads as the German forced
track. Here the target replaces only the language: ``Film.de.forced.srt``.
"""

import logging
import os
from typing import NamedTuple

from services.sidecar_lookup import is_exact_language, matching_sidecars
from subtitle_filename import ParsedFilename, parse_sidecar_of, parse_subtitle_filename
from translator._helpers import _fail_result, _skip_result
from translator.target_resolution import resolve_translation_target

logger = logging.getLogger(__name__)


class SidecarSource(NamedTuple):
    path: str
    #: The video it belongs to; only the name counts when no video is there.
    video: str
    parsed: ParsedFilename


def sidecar_source(path: str) -> SidecarSource | None:
    """``path`` as a subtitle with a language in its name, or None (a video, ``Film.srt``)."""
    from providers.download_manager import _video_for_sidecar

    path = str(path)
    parsed = parse_subtitle_filename(path)
    if parsed is None or parsed.is_backup:
        return None
    video = _video_for_sidecar(path)
    if video:
        parsed = parse_sidecar_of(path, os.path.splitext(os.path.basename(video))[0])
        return SidecarSource(path, video, parsed) if parsed else None
    return SidecarSource(path, os.path.join(os.path.dirname(path), f"{parsed.base}.mkv"), parsed)


def _existing_target(source: SidecarSource, language: str) -> str | None:
    """A file of the target language and the same kind, in any format."""
    kind = set(source.parsed.modifiers)
    for path, parsed in matching_sidecars(source.video, language, occupancy=True):
        if set(parsed.modifiers) == kind and is_exact_language(parsed.language, language):
            return path
    return None


def translate_sidecar(
    source: SidecarSource,
    *,
    force=False,
    arr_context=None,
    target_language=None,
    target_language_name=None,
    source_language=None,
):
    """Translate ``source`` into a sidecar of the same kind next to it.

    An existing file of that language and kind is kept unless ``force`` is set;
    then it is backed up before it is replaced.
    """
    import translator.core as _core
    from translator.jobs import _notify_integrations, _record_config_hash_for_result

    if not os.path.exists(source.path):
        raise FileNotFoundError(f"File not found: {source.path}")
    if not target_language:
        resolved = resolve_translation_target(source.video, arr_context)
        target_language, target_language_name = resolved.code, resolved.name
    # The name says what the file is; a caller's preference is about other sources.
    language = source.parsed.language or source_language
    if is_exact_language(language, target_language):
        return _fail_result(f"The subtitle is already in the target language ({target_language})")
    if not force:
        existing = _existing_target(source, target_language)
        if existing:
            logger.info("Not translating %s: %s already exists", source.path, existing)
            return _skip_result(f"{os.path.basename(existing)} already exists")

    options = {
        "target_language": target_language,
        "arr_context": arr_context,
        "source_language": language,
        "modifiers": source.parsed.modifiers[::-1],  # parsed right to left
    }
    if source.parsed.extension in ("ass", "ssa"):
        result = _core._translate_external_ass(
            source.video, source.path, target_language_name=target_language_name, **options
        )
    else:
        result = _core.translate_srt_from_file(source.video, source.path, **options)
    if result and result["success"]:
        _record_config_hash_for_result(result, source.video)
        _notify_integrations(arr_context, file_path=source.video)
    return result
