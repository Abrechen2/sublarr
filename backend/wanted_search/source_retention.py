"""Ownership of downloaded translation sources across all wanted workflows."""

import logging
import os

from config_language_data import _get_language_tags
from utils.file_revision import file_sha256, regular_stat

logger = logging.getLogger(__name__)


def disposable_source(path: str, language: str, settings, *, preexisting: set[str], item=None):
    """Return a file identity only for genuinely temporary translation input.

    A real sidecar can stand in for an embedded track during a concurrent
    remux. A translation finishing later cannot remove that only copy.
    Both cleanups decide per file: the queue drain with the series/movie's
    own track policy, the library sweep with its rule's keep_languages, so
    those count here too. Anything that cannot be resolved keeps the file:
    a leftover source costs disk space, a deleted one can be the only copy.
    """
    if path in preexisting:
        return None
    if _may_stand_in(language, settings, item):
        return None
    try:
        return _identity(path)
    except OSError:
        return None


def _may_stand_in(language: str, settings, item) -> bool:
    """Whether a cleanup could treat a sidecar in ``language`` as a real one."""
    from services.foreign_tracks.select import SIDECAR_DROP

    if getattr(settings, "cleanup_sidecar_policy", "") == SIDECAR_DROP:
        return True
    protected = _as_list(getattr(settings, "cleanup_foreign_tracks_keep_languages", ()))
    try:
        if item is not None and _item_policy(item) != "keep":
            return True
        if getattr(settings, "foreign_track_sweep_enabled", False):
            protected += _sweep_keep_languages()
    except Exception:  # noqa: BLE001 — unresolvable: keep the file
        return True
    return any(_get_language_tags(language) & _get_language_tags(code) for code in protected)


def _item_policy(item) -> str:
    """'keep' unless the item's effective track policy drops for real sidecars."""
    from services.foreign_track_cleanup import settings_ids
    from services.foreign_tracks.policy import resolve_policy
    from services.foreign_tracks.select import SIDECAR_DROP

    series_id, movie_id = settings_ids(item)
    policy = resolve_policy(
        series_id=series_id, movie_id=movie_id, instance_name=item.get("instance_name")
    )
    if policy is None:
        return "unknown"
    return "drop" if policy.sidecar_policy == SIDECAR_DROP else "keep"


def _sweep_keep_languages() -> list[str]:
    from db.repositories.cleanup import CleanupRepository
    from services.foreign_tracks.sweep import _find_rule

    rule = _find_rule(CleanupRepository())
    if rule is None:
        return []
    return _as_list((rule.get("config_json") or {}).get("keep_languages"))


def _as_list(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [code for code in value.split(",") if code]
    return [str(code) for code in value]


def _identity(path):
    info = regular_stat(path)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, file_sha256(path)


def remove_temporary_source(path: str, identity) -> None:
    try:
        if identity and _identity(path) == identity:
            os.remove(path)
    except FileNotFoundError:
        return  # already consumed or moved elsewhere
    except OSError as exc:
        logger.warning("Cannot safely remove temporary translation source %s: %s", path, exc)


def existing_sources(path: str) -> set[str]:
    """The provider may correct the extension when saving."""
    from services.sidecar_lookup import matching_sidecars
    from subtitle_filename import parse_subtitle_filename

    base = os.path.splitext(path)[0]
    existing = {
        base + suffix
        for suffix in (".ass", ".srt", ".vtt", ".ssa", ".sub")
        if os.path.lexists(base + suffix)
    }
    parsed = parse_subtitle_filename(path)
    if parsed:
        video = os.path.join(os.path.dirname(path), parsed.base + ".mkv")
        existing.update(p for p, _ in matching_sidecars(video, parsed.language))
    return existing
