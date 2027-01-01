"""Sonarr's series and episodes for a video, over every configured instance.

An audit that asked only the first instance took every video of a second one for a
video Sonarr knows nothing about, and called its correct absolute numbers wrong. The
same happened while Sonarr was down, because ``get_series`` answers [] for an outage.
Here an unanswered request is ``SonarrUnavailableError``, never "no such series".
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


class SonarrUnavailableError(Exception):
    """A configured Sonarr instance gave no answer, so nothing can be concluded."""


class SonarrLibrary:
    """Each instance's series list once, each series' episodes once."""

    def __init__(self) -> None:
        self._clients: list | None = None
        self._series: dict[int, list | None] = {}
        self._episodes: dict[tuple[int, int], list | None] = {}
        self._owners: dict[str, tuple[int, dict] | None] = {}

    def _instances(self) -> list:
        if self._clients is None:
            from config import get_sonarr_instances
            from sonarr_client import get_sonarr_client

            names = [i.get("name") for i in get_sonarr_instances() or []]
            # Without named instances the default client covers the legacy settings.
            found = [get_sonarr_client(n) for n in names if n] if all(names) else []
            self._clients = [c for c in found or [get_sonarr_client()] if c is not None]
        return self._clients

    @property
    def configured(self) -> bool:
        return bool(self._instances())

    def series_of(self, video: str) -> tuple[int, dict] | None:
        """``(instance index, series)`` owning ``video``; None when no instance has it."""
        from config import map_path
        from services.suspect_sidecars import _is_under

        folder = os.path.dirname(video)
        if folder in self._owners:
            return self._owners[folder]
        best, best_len, silent = None, -1, False
        for index, client in enumerate(self._instances()):
            if index not in self._series:
                self._series[index] = client.list_series()
            listed = self._series[index]
            if listed is None:
                silent = True
                continue
            for series in listed:
                path = map_path(series.get("path") or "")
                if series.get("id") and len(path) > best_len and _is_under(video, path):
                    best, best_len = (index, series), len(path)
        if best is None and silent:
            raise SonarrUnavailableError("series list")
        self._owners[folder] = best
        return best

    def episodes_of(self, owner: tuple[int, dict]) -> list:
        """The episode rows of an owner from :meth:`series_of`."""
        index, series = owner
        key = (index, series["id"])
        if key not in self._episodes:
            self._episodes[key] = self._instances()[index].list_episodes(series["id"])
        rows = self._episodes[key]
        if rows is None:
            raise SonarrUnavailableError(f"episodes of series {series['id']}")
        return rows


def season_sizes(rows: list) -> dict[int, int]:
    """Episodes per season, for seasons without a gap only: a gap is not a season size."""
    numbers: dict[int, set[int]] = {}
    for row in rows:
        season, number = row.get("seasonNumber"), row.get("episodeNumber")
        if isinstance(season, int) and isinstance(number, int) and number > 0:
            numbers.setdefault(season, set()).add(number)
    return {s: len(found) for s, found in numbers.items() if max(found) == len(found)}
