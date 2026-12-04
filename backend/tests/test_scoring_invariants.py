"""Invariants of ``compute_score`` that every future change has to keep (Forgejo #30-#33).

#30 the score equals the sum of its breakdown; #31 scoring is deterministic and
idempotent; #32 an ASS result never ranks below the identical non-ASS one;
#33 adding a match never lowers the score. Each is checked over every bundled
preset, the HI and forced preferences and every subset of match signals.
"""

from __future__ import annotations

import itertools
from unittest.mock import patch

import pytest

from providers.base import (
    EPISODE_SCORES,
    MOVIE_SCORES,
    SubtitleFormat,
    SubtitleResult,
    VideoQuery,
    compute_score,
)

_PRESETS = ["", "anime", "tv", "movies"]
_PREFERENCES = ["include", "prefer", "exclude", "only"]
_EPISODE_SIGNALS = ["hash", "series", "year", "season", "episode", "release_group", "source"]
_MOVIE_SIGNALS = ["hash", "title", "year", "release_group", "source"]


@pytest.fixture(autouse=True)
def _fixed_weights():
    def weights(score_type):
        return dict(EPISODE_SCORES if score_type == "episode" else MOVIE_SCORES)

    with (
        patch("providers.base._get_cached_weights", side_effect=weights),
        patch("providers.base._get_cached_modifier", return_value=0),
    ):
        yield


def _query(kind="episode", preset="", hi="include", forced="include"):
    if kind == "episode":
        return VideoQuery(
            series_title="Show",
            season=1,
            episode=2,
            languages=["de"],
            scoring_preset=preset,
            hi_preference=hi,
            forced_scoring=forced,
        )
    return VideoQuery(
        title="Movie",
        languages=["de"],
        scoring_preset=preset,
        hi_preference=hi,
        forced_scoring=forced,
    )


def _result(matches, fmt=SubtitleFormat.SRT, *, hi=False, forced=False, provider="test"):
    return SubtitleResult(
        provider_name=provider,
        subtitle_id="1",
        language="de",
        format=fmt,
        matches=set(matches),
        hearing_impaired=hi,
        forced=forced,
    )


def _subsets(items):
    for size in range(len(items) + 1):
        yield from itertools.combinations(items, size)


def _score(matches, query, fmt=SubtitleFormat.SRT, **flags):
    result = _result(matches, fmt, **flags)
    return compute_score(result, query), result


@pytest.mark.parametrize("preset", _PRESETS)
@pytest.mark.parametrize("hi", _PREFERENCES)
@pytest.mark.parametrize("forced_pref", _PREFERENCES)
def test_score_equals_the_sum_of_its_breakdown(preset, hi, forced_pref):
    """#30"""
    for kind, signals in (("episode", _EPISODE_SIGNALS), ("movie", _MOVIE_SIGNALS)):
        query = _query(kind, preset, hi, forced_pref)
        for matches in _subsets(signals[:4]):
            for fmt, hearing, forced in itertools.product(
                (SubtitleFormat.SRT, SubtitleFormat.ASS), (False, True), (False, True)
            ):
                score, result = _score(matches, query, fmt, hi=hearing, forced=forced)
                assert score == sum(result.score_breakdown.values()), (
                    preset,
                    hi,
                    forced_pref,
                    matches,
                    result.score_breakdown,
                )


@pytest.mark.parametrize("preset", _PRESETS)
def test_scoring_is_deterministic_and_idempotent(preset):
    """#31"""
    query = _query("episode", preset)
    matches = ["series", "season", "episode", "release_group", "source", "year"]
    first, first_result = _score(matches, query, SubtitleFormat.ASS)
    again, again_result = _score(list(reversed(matches)), query, SubtitleFormat.ASS)
    assert first == again
    assert first_result.score_breakdown == again_result.score_breakdown
    # scoring the same object a second time must not add to it
    assert compute_score(first_result, query) == first
    assert first_result.score_breakdown == again_result.score_breakdown


@pytest.mark.parametrize("preset", _PRESETS)
@pytest.mark.parametrize("kind,signals", [("episode", _EPISODE_SIGNALS), ("movie", _MOVIE_SIGNALS)])
def test_ass_never_ranks_below_the_identical_non_ass_result(preset, kind, signals):
    """#32"""
    query = _query(kind, preset)
    for matches in _subsets(signals):
        srt, _ = _score(matches, query, SubtitleFormat.SRT)
        ass, _ = _score(matches, query, SubtitleFormat.ASS)
        assert ass >= srt, (preset, matches, ass, srt)


@pytest.mark.parametrize("preset", _PRESETS)
@pytest.mark.parametrize("kind,signals", [("episode", _EPISODE_SIGNALS), ("movie", _MOVIE_SIGNALS)])
def test_adding_a_match_never_lowers_the_score(preset, kind, signals):
    """#33"""
    query = _query(kind, preset)
    for fmt in (SubtitleFormat.SRT, SubtitleFormat.ASS):
        for base in _subsets(signals):
            before, _ = _score(base, query, fmt)
            for extra in signals:
                if extra in base:
                    continue
                after, result = _score((*base, extra), query, fmt)
                assert after >= before, (
                    preset,
                    fmt,
                    base,
                    extra,
                    before,
                    after,
                    result.score_breakdown,
                )
