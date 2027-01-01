"""Resolve ambiguous S01 claims for one series during one duplicate scan."""

from __future__ import annotations

import logging
from collections import defaultdict
from functools import cached_property

logger = logging.getLogger(__name__)


class SeriesNumbering:
    """Load Sonarr's full episode list only when a release or header might be absolute."""

    def __init__(self, series_key: str) -> None:
        self.series_key = series_key

    def _episodes(self) -> list:
        from config import get_sonarr_instances
        from services.instance_scope import default_instance_name
        from sonarr_client import get_sonarr_client

        parts = self.series_key.split("|", 2)
        if len(parts) != 3 or parts[1] != "sonarr" or not parts[2].isdigit():
            return []
        name = parts[0] or default_instance_name("series")
        # A missing instance must not fall back to another one with the same series id.
        configured = {i.get("name") for i in get_sonarr_instances() or []}
        if (configured or name) and name not in configured:
            return []
        client = get_sonarr_client(name or None)
        rows = client.get_episodes(int(parts[2])) if client else None
        return rows if isinstance(rows, list) else []

    @cached_property
    def _numbers(self) -> tuple[dict[int, int], dict[tuple[int, int], int]]:
        seasons: dict[int, set[int]] = defaultdict(set)
        absolute = {}
        try:
            for row in self._episodes():
                season, number = row["seasonNumber"], row["episodeNumber"]
                if not isinstance(season, int) or not isinstance(number, int) or number < 1:
                    continue
                seasons[season].add(number)
                value = row.get("absoluteEpisodeNumber")
                if isinstance(value, int) and value > 0:
                    absolute[season, number] = value
        except Exception as exc:  # noqa: BLE001 — optional evidence, even on a failed recheck
            logger.debug("Duplicate audit: episode numbering unavailable (%s)", type(exc).__name__)
            return {}, {}
        # A gap is not a season size. Never count the videos present on disk instead.
        sizes = {s: len(numbers) for s, numbers in seasons.items() if max(numbers) == len(numbers)}
        return sizes, absolute

    def absolute(self, season: int, episode: int) -> int | None:
        """The episode's number counted over all seasons, None when Sonarr cannot say."""
        from services.wrong_episode_audit import _absolute_from_sizes

        sizes, absolute = self._numbers
        return absolute.get((season, episode)) or _absolute_from_sizes(season, episode, sizes)

    def may_be_absolute(
        self, season: int, episodes: list[int], claimed: set[int], *, own_season: bool = False
    ) -> bool:
        """Whether a claimed number may be one of the episodes' absolute numbers.

        ``own_season``: the number was given for the video's own season. Without Sonarr it
        then counts only when it lies far enough past the episode.
        """
        from services.wrong_episode_audit import could_be_absolute

        if season <= 1 or not claimed or max(claimed) <= min(episodes):
            return False
        for episode in episodes:
            number = self.absolute(season, episode)
            if number is None:
                if not own_season or could_be_absolute(season, episode, max(claimed)):
                    return True
            elif number in claimed:
                return True
        return False
