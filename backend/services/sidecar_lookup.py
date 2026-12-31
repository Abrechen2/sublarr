"""Look up the *actual* spelling of a video's sidecars on case-sensitive shares."""

from __future__ import annotations

import logging
import os

from config_language_data import _get_language_tags, normalize_language_code
from subtitle_filename import ParsedFilename, parse_subtitle_filename

logger = logging.getLogger(__name__)

_PARTIAL = frozenset({"forced", "sign", "signs", "song"})


def matches_language(actual: str, wanted: str) -> bool:
    """Match aliases and regional forms without merging different explicit script targets."""
    tag = normalize_language_code(actual)
    code = normalize_language_code(wanted)
    return bool(code) and (tag in _get_language_tags(code) or tag.startswith(code + "-"))


def is_partial(parsed: ParsedFilename) -> bool:
    """Signs and forced tracks do not cover the full dialogue. SDH, CC and HI can."""
    return not _PARTIAL.isdisjoint(parsed.modifiers)


def matching_sidecars(
    video: str, language: str | None = None, *, occupancy: bool = False
) -> list[tuple[str, ParsedFilename]]:
    """Active single-language files, main track and canonical language first.

    Only an exact stem identifies a file we may use. A collision check is more
    conservative: case-only differences or dangling links also block a write,
    and callers must handle an unreadable directory. Never follow links here.
    """
    folder, stem = os.path.split(os.path.splitext(video)[0])
    prefix = stem + "."
    folded = prefix.casefold()
    canonical = normalize_language_code(language or "")
    found = []
    try:
        with os.scandir(folder or ".") as entries:
            for entry in entries:
                if not entry.name.startswith(prefix) and not (
                    occupancy and entry.name.casefold().startswith(folded)
                ):
                    continue
                parsed = parse_subtitle_filename(entry.name)
                if parsed is None or parsed.is_backup:
                    continue
                if parsed.base != stem and not (
                    occupancy and parsed.base.casefold() == stem.casefold()
                ):
                    continue
                if language is not None and not matches_language(parsed.language, language):
                    continue
                if occupancy or entry.is_file(follow_symlinks=False):
                    found.append((os.path.join(folder, entry.name), parsed))
    except OSError as exc:
        if occupancy:
            raise
        logger.debug("Cannot list sidecars for %s: %s", video, exc)
        return []

    def preference(pair):
        path, parsed = pair
        return (
            bool(parsed.modifiers),
            parsed.language != canonical,
            path != f"{os.path.splitext(video)[0]}.{parsed.language}.{parsed.extension}",
            path,
        )

    return sorted(found, key=preference)
