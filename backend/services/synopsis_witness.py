"""The episode synopsis as a content witness for a sidecar (GitHub #271).

The timing evidence of the language-agreement audit needs a second track of the
same video. A video whose only subtitle is one downloaded sidecar has none, so a
sidecar that holds a different episode of the season (uploaders disagree on the
numbering after a two-part pilot or a recap) passes unseen. Sonarr's overview of
each episode says what happens in it: the words only one episode's synopsis
uses name that episode, and a sidecar that says them is that episode's.

Scoring (per sidecar, per episode of the season): the episode's own words that
the sidecar says, each weighted by how rare it is among the sidecar's lines and
damped by how often it repeats, times the share of the episode's words found, so
one incidental word cannot decide. A sidecar is reported only when another
episode beats its own by ``MIN_RATIO`` and no other sidecar of the season reads
more like that episode. Only English sidecars are judged, see ``OVERVIEW_LANGUAGE``. Two or more sidecars that all read as
the same other episode mean the scorer failed, not that several files are wrong;
byte-identical copies are one piece of evidence, not several. The season before
the sidecar's own is scored too, since a file saved for the wrong season (a
season 1 file beside season 2) otherwise has no episode to read as.
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections import Counter
from collections.abc import Hashable
from dataclasses import dataclass
from typing import Protocol

from services.agreement_evidence import EVIDENCE_SYNOPSIS, KIND_CONTENT, Alignment, Track, Verdict

logger = logging.getLogger(__name__)

#: Another episode must score at least this many times the sidecar's own episode.
#: At 2 a real library of 1,450 English files had 37 wrong findings, at 3 with the
#: best-of-season rule in ``judge_season`` it had 4.
MIN_RATIO = 3.0
#: An episode needs this many words of its own (in no other overview of the season)
#: to be scored; a synopsis of one short sentence cannot vouch for or against a file.
MIN_UNIQUE_WORDS = 8
#: The sidecar must say at least this many of the other episode's words, and this share.
MIN_MATCHED_WORDS = 4
MIN_COVERAGE = 0.15
#: The language of Sonarr's overviews, and the only one a sidecar is read in. In another
#: language only names could match, and everyday words do by accident ("war", "die", "was",
#: "will" in German): over a real library that gave more false findings than true ones.
OVERVIEW_LANGUAGE = "en"
_WORD = re.compile(r"[^\W\d_]{3,}")


def words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def unique_words(overviews: dict[int, str]) -> dict[int, frozenset[str]]:
    """Per episode the words of its overview that no other overview of the season uses."""
    sets = {episode: set(words(text)) for episode, text in overviews.items()}
    return {
        episode: frozenset(own - set().union(*(o for e, o in sets.items() if e != episode)))
        for episode, own in sets.items()
    }


def _line_counts(lines: list[str]) -> tuple[Counter, Counter]:
    """``(occurrences, number of lines containing it)`` per word of the sidecar."""
    total, in_lines = Counter(), Counter()
    for line in lines:
        found = words(line)
        total.update(found)
        in_lines.update(set(found))
    return total, in_lines


def score_episodes(lines: list[str], episode_words: dict[int, frozenset[str]]) -> dict[int, float]:
    """How strongly the sidecar's ``lines`` speak the words of each episode."""
    total, in_lines = _line_counts(lines)
    scores = {}
    for episode, vocabulary in episode_words.items():
        matched = [w for w in vocabulary if w in total]
        if len(matched) < MIN_MATCHED_WORDS or len(matched) / len(vocabulary) < MIN_COVERAGE:
            scores[episode] = 0.0
            continue
        weight = sum(
            math.log(1 + len(lines) / in_lines[w]) * (1 + math.log(total[w])) for w in matched
        )
        scores[episode] = weight * len(matched) / len(vocabulary)
    return scores


@dataclass(frozen=True)
class SynopsisReading:
    """Where one sidecar reads like another episode."""

    episode: Hashable
    own_score: float
    other_score: float


def read_sidecar(
    episode: Hashable, lines: list[str], episode_words: dict[Hashable, frozenset[str]]
) -> SynopsisReading | None:
    """The other episode this sidecar reads like, or None when it fits its own (or nothing)."""
    if len(episode_words.get(episode, ())) < MIN_UNIQUE_WORDS:
        return None
    scores = score_episodes(lines, episode_words)
    own = scores.get(episode, 0.0)
    rivals = {
        e: s
        for e, s in scores.items()
        if e != episode and s > 0 and len(episode_words[e]) >= MIN_UNIQUE_WORDS
    }
    if not rivals:
        return None
    best = max(rivals, key=rivals.__getitem__)
    ranked = sorted(rivals.values(), reverse=True)
    if len(ranked) > 1 and ranked[0] < ranked[1] * MIN_RATIO:
        return None  # no single episode stands out
    if rivals[best] < own * MIN_RATIO:
        return None
    return SynopsisReading(best, round(own, 2), round(rivals[best], 2))


def judge_season(
    sidecars: dict[str, tuple[Hashable, list[str]]], overviews: dict[Hashable, str]
) -> dict[str, SynopsisReading]:
    """The sidecars of one season and language that read like another episode.

    ``sidecars`` maps a sidecar path to ``(its episode, its dialogue lines)``: two
    editions of one episode are two sidecars, each judged on its own bytes. An
    episode is any hashable key; the witness uses ``(season, episode)``.
    """
    vocabulary = unique_words(overviews)
    readings = {}
    for path, (episode, lines) in sidecars.items():
        reading = read_sidecar(episode, lines, vocabulary)
        if reading is not None:
            readings[path] = reading
    contents = {tuple(sidecars[path][1]) for path in readings}
    if len(contents) >= 2 and len({r.episode for r in readings.values()}) == 1:
        return {}  # different files all read as one episode: the scorer failed
    # The file that really is the other episode says its words most of all.
    scores = [score_episodes(lines, vocabulary) for _episode, lines in sidecars.values()]
    return {
        path: reading
        for path, reading in readings.items()
        if reading.other_score >= round(max(s[reading.episode] for s in scores), 2)
    }


class OverviewSource(Protocol):
    def season_overviews(self, video: str, season: int) -> dict[int, str]: ...


class SonarrOverviews:
    """Sonarr's episode overviews, one request per series."""

    def __init__(self) -> None:
        from services.sonarr_library import SonarrLibrary

        self._library = SonarrLibrary()

    def season_overviews(self, video: str, season: int) -> dict[int, str]:
        from services.sonarr_library import SonarrUnavailableError

        try:
            owner = self._library.series_of(video)
            rows = self._library.episodes_of(owner) if owner else []
        except SonarrUnavailableError as exc:
            logger.debug("synopsis witness: Sonarr gave no answer: %s", exc)
            return {}
        return {
            e["episodeNumber"]: e.get("overview") or ""
            for e in rows
            if e.get("seasonNumber") == season and isinstance(e.get("episodeNumber"), int)
        }


def _dialogue(path: str) -> list[str]:
    from subtitle_dialogue import dialogue_events

    try:
        with open(path, "rb") as fh:
            events = dialogue_events(fh.read()) or []
    except OSError:
        return []
    return [text for _start, _end, text in events]


class SynopsisWitness:
    """Judges a video's sidecars against the synopses of its season, one season at a time."""

    def __init__(self, overviews: OverviewSource | None = None) -> None:
        self._overviews = overviews if overviews is not None else SonarrOverviews()
        self._seasons: dict[tuple[str, int, str], dict[str, SynopsisReading]] = {}

    def _season(self, video: str, season: int, language: str) -> dict[str, SynopsisReading]:
        key = (os.path.dirname(video), season, language)
        if key not in self._seasons:
            try:
                self._seasons[key] = self._judge(video, season, language)
            except Exception as exc:  # noqa: BLE001 — an optional witness never costs the other evidence
                logger.warning("synopsis witness: skipped season %s of %s: %s", season, key[0], exc)
                self._seasons[key] = {}
        return self._seasons[key]

    def _judge(self, video: str, season: int, language: str) -> dict[str, SynopsisReading]:
        from services import agreement_tracks as tracks
        from services.cleanup_executors import VIDEO_EXTENSIONS
        from services.wrong_episode_audit import _video_numbering

        overviews: dict[tuple[int, int], str] = {}
        for wanted in (season - 1, season):
            if wanted >= 1:
                for number, text in self._overviews.season_overviews(video, wanted).items():
                    overviews[(wanted, number)] = text
        if len([k for k, t in overviews.items() if t and k[0] == season]) < 2:
            return {}
        lines: dict[str, tuple[tuple[int, int], list[str]]] = {}
        folder = os.path.dirname(video)
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.splitext(name)[1].lower() not in VIDEO_EXTENSIONS:
                continue
            numbering = _video_numbering(path)
            if numbering is None or numbering[0] != season or len(numbering[1]) != 1:
                continue
            for track in tracks.sidecar_tracks(path):
                if track.language == language:
                    lines[track.path] = ((season, numbering[1][0]), _dialogue(track.path))
        return judge_season({p: el for p, el in lines.items() if el[1]}, overviews)

    def verdicts(self, video: str, sidecars: list[Track]) -> list[Verdict]:
        """A verdict for each sidecar of ``video`` that reads like another episode."""
        from services.wrong_episode_audit import _video_numbering

        numbering = _video_numbering(video)
        if numbering is None or len(numbering[1]) != 1:
            return []
        season = numbering[0]
        found = []
        for sidecar in sidecars:
            if sidecar.language.split("-")[0].lower() != OVERVIEW_LANGUAGE:
                continue
            reading = self._season(video, season, sidecar.language).get(sidecar.path)
            if reading is None:
                continue
            reference = Track(language=sidecar.language, starts=())
            found.append(
                Verdict(
                    sidecar,
                    reference,
                    KIND_CONTENT,
                    (EVIDENCE_SYNOPSIS,),
                    Alignment(0.0, 0.0, 0.0, 0.0),
                    detail={
                        "season": reading.episode[0],
                        "episode": reading.episode[1],
                        "own": reading.own_score,
                        "other": reading.other_score,
                    },
                )
            )
        return found
