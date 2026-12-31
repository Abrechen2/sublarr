"""Does a sidecar say what its episode's synopsis says? A content witness for lone sidecars.

The other witnesses of the language-agreement audit come from the video: an embedded
text track, its length, or the same dialogue next to another episode. A video whose
only subtitle is one downloaded sidecar has none of them, so a file holding another
episode of the same season, with a plausible timing shape and a release name that
claims the right episode, passes every check. That is where uploaders disagree on
numbering (a two-part pilot counted as one, a recap counted as an episode).

Sonarr's episode list carries each episode's overview. Within one season, the words of
an overview that appear in no other overview of that season describe that episode
alone. A sidecar is scored against every episode's word set:

* rare words weigh more (IDF over the season's sidecars), so a word every episode says
  counts for little;
* repeats are damped (sublinear term frequency), so one name said fifty times does not
  outweigh the rest;
* the sum is multiplied by the share of the episode's words the sidecar contains
  (coverage), so one incidental word cannot decide it.

A sidecar is named only when another episode scores ``RATIO`` times its own episode or
more. When two or more sidecars of a season all read as the same other episode, the
scorer is failing on that season (a recurring guest, a shared location), not several
files being wrong: they are counted as unclear and none is named.

Overviews are written in one language, ``SYNOPSIS_LANGUAGE`` (Sonarr's metadata comes
from TheTVDB in English), so only sidecars of that language are scored. Pure functions
over text, plus :func:`sonarr_episodes`, which reads the overviews from Sonarr.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: The language the overviews are written in; sidecars of other languages are not scored.
SYNOPSIS_LANGUAGE = "en"
#: Shorter words are mostly function words in any language.
MIN_WORD_LENGTH = 3
#: An episode whose overview leaves fewer distinct words cannot be told apart.
MIN_EPISODE_WORDS = 3
#: Another episode must find at least this many of its words in the sidecar ...
MIN_MATCHED = 2
#: ... and at least this share of them.
MIN_COVERAGE = 0.25
#: How much better another episode must score than the sidecar's own.
RATIO = 2.0

EVIDENCE_SYNOPSIS = "synopsis_names_other_episode"

_WORD = re.compile(r"[^\W\d_]+")


@dataclass(frozen=True)
class Episode:
    season: int
    #: ``S01E05``.
    label: str
    overview: str


@dataclass(frozen=True)
class Score:
    value: float
    matched: int
    coverage: float


@dataclass(frozen=True)
class SynopsisVerdict:
    video: str
    sidecar: str
    #: The sidecar's own episode and its score.
    episode: str
    own: float
    #: The episode whose synopsis the sidecar reads like, its video and its score.
    other_episode: str
    other_video: str
    other: float


def words(text: str) -> list[str]:
    """The words of ``text``, case-folded, digits and short words left out."""
    return [w for w in _WORD.findall(text.casefold()) if len(w) >= MIN_WORD_LENGTH]


def distinct_words(overviews: dict[str, str]) -> dict[str, frozenset[str]]:
    """Per key, the words of its overview that appear in no other overview."""
    sets = {key: set(words(text)) for key, text in overviews.items()}
    seen = Counter(w for found in sets.values() for w in found)
    return {key: frozenset(w for w in found if seen[w] == 1) for key, found in sets.items()}


def idf(documents: list[Counter]) -> Callable[[str], float]:
    """Smoothed inverse document frequency over ``documents``: never below 1."""
    count = len(documents)
    frequency = Counter(w for doc in documents for w in doc)
    return lambda word: 1.0 + math.log((1 + count) / (1 + frequency[word]))


def score(terms: Counter, episode_words: frozenset[str], weight: Callable[[str], float]) -> Score:
    """How much of ``episode_words`` the text with ``terms`` says, weighted and covered."""
    matched = [w for w in episode_words if terms[w]]
    if not episode_words or not matched:
        return Score(0.0, 0, 0.0)
    total = sum(weight(w) * (1.0 + math.log(terms[w])) for w in matched)
    coverage = len(matched) / len(episode_words)
    return Score(total * coverage, len(matched), coverage)


def judge_season(
    episodes: dict[str, Episode], texts: dict[str, tuple[str, str]]
) -> tuple[list[SynopsisVerdict], int]:
    """The sidecars of one season whose dialogue reads like another episode's synopsis.

    ``episodes`` maps each video to its episode, ``texts`` a video to ``(sidecar path,
    dialogue text)``. Returns the verdicts and the number of sidecars left unclear
    because several read as the same other episode.
    """
    distinct = distinct_words({video: ep.overview for video, ep in episodes.items()})
    usable = {v: found for v, found in distinct.items() if len(found) >= MIN_EPISODE_WORDS}
    if len(usable) < 2:
        return [], 0
    terms = {video: Counter(words(text)) for video, (_path, text) in texts.items()}
    weight = idf(list(terms.values()))
    candidates: dict[str, list[SynopsisVerdict]] = defaultdict(list)
    for video, found in terms.items():
        if video not in usable or not found:
            continue
        own = score(found, usable[video], weight)
        best_video, best = "", Score(0.0, 0, 0.0)
        for other, other_words in usable.items():
            if other == video:
                continue
            got = score(found, other_words, weight)
            if got.value > best.value:
                best_video, best = other, got
        if (
            best.matched < MIN_MATCHED
            or best.coverage < MIN_COVERAGE
            or best.value < RATIO * own.value
        ):
            continue
        candidates[best_video].append(
            SynopsisVerdict(
                video=video,
                sidecar=texts[video][0],
                episode=episodes[video].label,
                own=round(own.value, 3),
                other_episode=episodes[best_video].label,
                other_video=best_video,
                other=round(best.value, 3),
            )
        )
    verdicts, unclear = [], 0
    for named in candidates.values():
        if len(named) >= 2:
            unclear += len(named)
        else:
            verdicts.extend(named)
    return sorted(verdicts, key=lambda v: v.video), unclear


def sidecar_text(path: str) -> str:
    """The dialogue of a sidecar as one text; empty when unreadable."""
    from subtitle_dialogue import dialogue_events

    try:
        with open(path, "rb") as fh:
            events = dialogue_events(fh.read()) or []
    except OSError:
        return ""
    return "\n".join(text for _start, _end, text in events)


def sonarr_episodes(series_key: str, videos: list[str]) -> dict[str, Episode]:
    """``{video: episode}`` for the videos of a Sonarr series whose episode has an overview.

    Two requests per series: the episodes (with their overview) and the episode files
    (their paths). A file that holds two episodes has two synopses and is left out.
    """
    scope, kind, raw_id = series_key.split("|", 2)
    if kind != "sonarr" or not raw_id.isdigit():
        return {}
    try:
        from config import map_path
        from sonarr_client import get_sonarr_client

        client = get_sonarr_client(scope or None)
        if client is None:
            return {}
        episodes = client.list_episodes(int(raw_id)) or []
        files = client.get_episode_files_by_series(int(raw_id)) or {}
    # No overviews, no witness.
    except Exception as exc:  # noqa: BLE001
        logger.debug("synopsis witness: no episodes for %s: %s", series_key, exc)
        return {}
    path_of = {fid: map_path(f["path"]) for fid, f in files.items() if f.get("path")}
    by_path: dict[str, list[dict]] = defaultdict(list)
    for episode in episodes:
        path = path_of.get(episode.get("episodeFileId"))
        if path:
            by_path[path].append(episode)
    wanted = set(videos)
    out: dict[str, Episode] = {}
    for path, found in by_path.items():
        if path not in wanted or len(found) != 1:
            continue
        episode = found[0]
        season, number = episode.get("seasonNumber"), episode.get("episodeNumber")
        overview = str(episode.get("overview") or "")
        if season is None or number is None or not overview.strip():
            continue
        out[path] = Episode(int(season), f"S{int(season):02d}E{int(number):02d}", overview)
    return out


def witness_series(
    series_key: str, videos: list[str], sidecar_of: Callable[[str], str | None]
) -> tuple[list[SynopsisVerdict], int]:
    """Judge every season of one series. ``sidecar_of(video)`` names the sidecar to score."""
    episodes = sonarr_episodes(series_key, videos)
    seasons: dict[int, dict[str, Episode]] = defaultdict(dict)
    for video, episode in episodes.items():
        seasons[episode.season][video] = episode
    verdicts, unclear = [], 0
    for season in sorted(seasons):
        members = seasons[season]
        if len(members) < 2:
            continue
        texts = {}
        for video in members:
            path = sidecar_of(video)
            text = sidecar_text(path) if path else ""
            if text:
                texts[video] = (path, text)
        found, left = judge_season(members, texts)
        verdicts.extend(found)
        unclear += left
    return verdicts, unclear
