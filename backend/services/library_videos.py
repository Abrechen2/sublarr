"""The episode videos of the library, for audits that must not depend on the wanted list.

A series whose subtitles are all present has no wanted rows, which is exactly where a
wrong subtitle hides (prod 2026-12: German sidecars present, English satisfied by an
embedded track). The listing comes from the same places the library pages read:

* each Sonarr instance: its series and, per series, the episode files in one request
  (``/episodefile?seriesId=``, remote paths mapped); when that answers nothing, the
  series folder is walked on disk;
* the standalone series' folders;
* wanted rows, which only add videos the other sources do not know.

Videos are grouped by series key (``<instance scope>|<kind>|<id>``), so two instances
sharing a series id stay apart. The result is cached for ``CACHE_TTL_S`` seconds.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass

from services.standalone_owner_keys import SERIES

logger = logging.getLogger(__name__)

CACHE_TTL_S = 60.0
_VIDEO_EXTS = (".mkv", ".mp4", ".m4v", ".webm", ".mov", ".avi", ".ts", ".wmv")

#: Listings remembered at once (the whole library plus the scopes asked for lately).
_CACHE_MAX_SCOPES = 32

_cache: dict[tuple, tuple[float, dict[str, list[str]]]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _walk(folder: str) -> list[str]:
    out = []
    for root, _dirs, files in os.walk(folder):
        out.extend(os.path.join(root, f) for f in files if f.lower().endswith(_VIDEO_EXTS))
    return out


def _series_videos(client, series: dict) -> list[str]:
    from config import map_path

    try:
        files = client.get_episode_files_by_series(series["id"])
    except Exception as exc:  # noqa: BLE001 — fall back to the folder
        logger.debug("library listing: no episode files for series %s: %s", series.get("id"), exc)
        files = {}
    paths = [map_path(f["path"]) for f in files.values() if f.get("path")]
    if paths:
        return paths
    folder = map_path(series.get("path") or "")
    return _walk(folder) if folder and os.path.isdir(folder) else []


def _scoped_series(client, series_id: int | None, path: str | None) -> list[dict] | None:
    """The series of one instance a scope touches, without listing their files.

    One series id is one request. A path needs the series list (one request) to find
    the series whose folder holds it, or the series below it when it is a folder.
    """
    from config import map_path

    if series_id is not None:
        found = client.get_series_by_id(series_id)
        return [found] if isinstance(found, dict) and found.get("id") is not None else []
    series = client.list_series()
    if series is None or not path:
        return series
    scoped = []
    for item in series:
        folder = map_path(item.get("path") or "")
        if folder and (_under(path, folder) or _under(folder, path)):
            scoped.append(item)
    return scoped


def _sonarr_listing(
    instance: str | None, series_id: int | None = None, path: str | None = None
) -> dict[str, list[str]]:
    import config
    from services.instance_scope import scope_for
    from sonarr_client import get_sonarr_client

    names = [str(i.get("name") or "") for i in (config.get_sonarr_instances() or [])]
    if instance:
        names = [n for n in names if n == instance]
    out: dict[str, list[str]] = {}
    for name in names or ([] if instance else [""]):
        try:
            client = get_sonarr_client(name or None)
            series = _scoped_series(client, series_id, path) if client else None
        except Exception as exc:  # noqa: BLE001 — one unreachable instance must not stop the rest
            logger.warning("library listing: Sonarr %r unavailable: %s", name, exc)
            continue
        for item in series or []:
            videos = _series_videos(client, item)
            if videos:
                out[f"{scope_for(SERIES, name or None)}|sonarr|{item['id']}"] = videos
    return out


def _standalone_listing(series_id: int | None = None) -> dict[str, list[str]]:
    from db.standalone import get_standalone_series
    from services.standalone_library import allowed_series_files

    out: dict[str, list[str]] = {}
    for series in get_standalone_series() or []:
        if series_id is not None and series.get("id") != series_id:
            continue
        try:
            files = [fp for fp, _parsed in allowed_series_files(series)]
        except Exception as exc:  # noqa: BLE001
            logger.warning("library listing: standalone series %s: %s", series.get("id"), exc)
            continue
        if files:
            out[f"|standalone|{series['id']}"] = files
    return out


def _wanted_listing(
    instance: str | None, series_id: int | None = None, path: str | None = None
) -> dict[str, list[str]]:
    import sqlalchemy as sa

    from db.models.core import WantedItem
    from extensions import db
    from services.instance_scope import instance_filter, scope_for

    query = db.session.query(
        WantedItem.file_path,
        WantedItem.sonarr_series_id,
        WantedItem.standalone_series_id,
        WantedItem.instance_name,
    ).filter(WantedItem.item_type == "episode")
    if instance:
        query = query.filter(instance_filter(SERIES, WantedItem.instance_name, instance))
    if series_id is not None:
        query = query.filter(
            sa.or_(
                WantedItem.sonarr_series_id == series_id,
                WantedItem.standalone_series_id == series_id,
            )
        )
    if path:
        base = path.rstrip("/\\")
        query = query.filter(
            sa.or_(
                WantedItem.file_path == base,
                WantedItem.file_path.startswith(base + "/", autoescape=True),
                WantedItem.file_path.startswith(base + "\\", autoescape=True),
            )
        )
    out: dict[str, list[str]] = {}
    for video, sonarr_id, standalone_id, instance_name in query:
        if not video:
            continue
        if sonarr_id is not None:
            key = f"{scope_for(SERIES, instance_name)}|sonarr|{sonarr_id}"
        elif standalone_id is not None:
            key = f"|standalone|{standalone_id}"
        else:
            key = f"|folder|{os.path.dirname(video)}"
        out.setdefault(key, []).append(video)
    return out


def library_videos(
    instance: str | None = None, *, series_id: int | None = None, path: str | None = None
) -> dict[str, list[str]]:
    """``{series key: sorted episode video paths}``; ``instance`` limits it to one Sonarr instance.

    ``series_id`` (a Sonarr or standalone series id) or ``path`` (a video or a folder)
    narrow what is asked of Sonarr to the series concerned: a preview of one video must
    not cost one request per series of the library. The keys of a narrowed listing may
    still hold videos outside ``path``; :func:`iter_library_videos` filters those.
    """
    now = time.monotonic()
    cache_key = (instance, series_id, path)
    with _cache_lock:
        hit = _cache.get(cache_key)
    if hit and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    merged: dict[str, set[str]] = {}
    sources = [
        _sonarr_listing(instance, series_id, path),
        _wanted_listing(instance, series_id, path),
    ]
    if not instance:
        sources.insert(1, _standalone_listing(series_id))
    for source in sources:
        for key, videos in source.items():
            merged.setdefault(key, set()).update(videos)
    listing = {key: sorted(videos) for key, videos in sorted(merged.items())}
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX_SCOPES:
            _cache.clear()
        _cache[cache_key] = (now, listing)
    return listing


@dataclass(frozen=True)
class LibraryVideo:
    path: str
    #: The Sonarr instance name; None for the default instance and for standalone series.
    instance: str | None
    #: ``sonarr`` or ``standalone`` ("folder" for a wanted row without a series).
    kind: str
    #: The Sonarr series id or the standalone series row id; None for ``folder``.
    series_id: int | None
    #: Parsed from the file name; None when it names no episode.
    season: int | None
    episode: int | None
    series_key: str


def _numbering(path: str) -> tuple[int | None, int | None]:
    try:
        from providers.episode_gate import parse_claims

        claims = parse_claims(os.path.basename(path))
        if claims.season_episodes:
            season, episodes = claims.season_episodes[0]
            return season, min(episodes)
    except Exception as exc:  # noqa: BLE001 — a name without numbering is a valid answer
        logger.debug("library listing: cannot parse %s: %s", path, exc)
    return None, None


def _under(path: str, base: str) -> bool:
    base = base.rstrip("/\\")
    return path == base or path.startswith(base + "/") or path.startswith(base + "\\")


def iter_library_videos(
    instance: str | None = None,
    series_id: int | None = None,
    path: str | None = None,
) -> Iterator[LibraryVideo]:
    """Every episode video of the library, the one enumerator the audits and sweeps share.

    ``instance`` limits it to one Sonarr instance (default: all, plus standalone series),
    ``series_id`` to one Sonarr or standalone series id, ``path`` to a video or a
    folder. Sources are described in the module docstring; the listing is cached.
    """
    if series_id is None and not path:
        listing = library_videos(instance)
    else:
        listing = library_videos(instance, series_id=series_id, path=path)
    for key, videos in listing.items():
        scope, kind, raw_id = key.split("|", 2)
        sid = int(raw_id) if kind != "folder" and raw_id.lstrip("-").isdigit() else None
        if series_id is not None and sid != series_id:
            continue
        for video in videos:
            if path and not _under(video, path):
                continue
            season, episode = _numbering(video)
            yield LibraryVideo(
                path=video,
                instance=scope or None,
                kind=kind,
                series_id=sid,
                season=season,
                episode=episode,
                series_key=key,
            )
