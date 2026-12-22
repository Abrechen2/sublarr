"""Ownership of downloaded translation sources across all wanted workflows."""

import os

from config_language_data import _get_language_tags


def disposable_source(path: str, language: str, settings, *, preexisting: set[str]):
    """Return a file identity only for genuinely temporary translation input.

    A real sidecar can stand in for an embedded track during a concurrent
    remux. A translation finishing later cannot remove that only copy.
    """
    if path in preexisting:
        return None
    if getattr(settings, "cleanup_sidecar_policy", "") == "drop_if_real_sidecar":
        return None
    protected = getattr(settings, "cleanup_foreign_tracks_keep_languages", ()) or ()
    if isinstance(protected, str):
        protected = protected.split(",")
    if any(_get_language_tags(language) & _get_language_tags(code) for code in protected):
        return None
    try:
        return _identity(path)
    except OSError:
        return None


def _identity(path):
    stat = os.stat(path, follow_symlinks=False)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def remove_temporary_source(path: str, identity) -> None:
    if identity and not os.path.islink(path) and _identity(path) == identity:
        os.remove(path)


def existing_sources(path: str) -> set[str]:
    """The provider may correct the extension when saving."""
    base = os.path.splitext(path)[0]
    return {
        base + suffix
        for suffix in (".ass", ".srt", ".vtt", ".ssa", ".sub")
        if os.path.lexists(base + suffix)
    }
