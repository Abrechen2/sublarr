"""Identity fields shared by direct, queued and retried translations."""

import re

from config_language_data import SUPPORTED_LANGUAGES

_LANGUAGE_LABELS = frozenset(entry["code"].upper() for entry in SUPPORTED_LANGUAGES)

_TEXT = ("series_title", "title", "imdb_id")
_NUMBERS = (
    "season",
    "episode",
    "year",
    "tmdb_id",
    "tvdb_id",
    "anidb_id",
    "anilist_id",
    "absolute_episode",
)


def identity(data):
    """Only copy bounded search metadata. Never pass request URLs, paths or flags."""
    result = {}
    for key in _TEXT:
        value = data.get(key)
        if isinstance(value, str) and 0 < len(value.strip()) <= 500:
            result[key] = value.strip()
    for key in _NUMBERS:
        value = data.get(key)
        if type(value) is int and (0 if key in ("season", "episode") else 1) <= value <= 2**31 - 1:
            result[key] = value
    return result


def wanted_identity(item):
    result = identity(item)
    # Wanted titles are display labels (often "Show — S02E03 [DE]").
    title = result.pop("title", "")
    # Match the scanner's exact suffix. Legacy jobs sometimes lack a target.
    base, separator, suffix = title.rpartition(" [")
    target = item.get("target_language")
    if separator and base.strip() and suffix.endswith("]"):
        tag = suffix[:-1]
        if (isinstance(target, str) and target and tag == target.upper()) or (
            not target and tag in _LANGUAGE_LABELS
        ):
            title = base.rstrip()
    if item.get("item_type") == "episode" or item.get("sonarr_episode_id"):
        match = re.fullmatch(r"S(\d{1,4})E(\d{1,6})", item.get("season_episode") or "", re.I)
        if match:
            result.setdefault("season", int(match[1]))
            result.setdefault("episode", int(match[2]))
            label = re.match(r"^(.+?)\s+[—–-]\s+S\d+E\d+\b", title, re.I)
            if label:
                result.setdefault("series_title", label[1])
            elif title and not re.search(r"\bS\d+E\d+\b", title, re.I):
                result.setdefault("series_title", title)
    elif title:
        result["title"] = title
    return result


def usable(query):
    if not query:
        return False
    if (
        query.series_title
        or getattr(query, "sonarr_episode_id", None)
        or query.episode is not None
        or query.season is not None
    ):
        return bool(
            (query.is_episode or query.absolute_episode is not None)
            and (
                query.series_title
                or query.imdb_id
                or query.tvdb_id
                or query.anidb_id
                or query.anilist_id
            )
        )
    return bool(query.title or query.imdb_id or query.tmdb_id)
