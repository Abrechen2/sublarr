"""Which file is the wrong one? The evidence rules of the language-agreement audit.

Real data 2026-12 (19 008 videos): "two sidecars do not time-match" raised 782
findings, 1 of 40 sampled was a problem of the flagged file. Two releases of one
episode differ by a second, split lines differently or carry typesetting; and when
two files really disagree, timing alone cannot say which one is wrong. A verdict
therefore needs a witness from the video itself: an embedded track, the video's
length, or the same dialogue lying next to another episode.
"""

from __future__ import annotations

import random

import pytest

from services.agreement_evidence import (
    AGREE,
    KIND_CONTENT,
    KIND_MISALIGNED,
    OFFSET,
    UNRELATED,
    Track,
    align,
    judge_video,
    relation,
)

DURATION = 1420.0


def _times(seed: int, n: int = 300, until: float = DURATION - 20) -> list[float]:
    rng = random.Random(seed)
    return sorted(round(rng.uniform(5.0, until), 2) for _ in range(n))


def _resplit(times: list[float], seed: int) -> list[float]:
    """Another release of the same episode: a few lines merged, a few added, jitter."""
    rng = random.Random(seed)
    kept = [t + rng.uniform(-0.2, 0.2) for t in times if rng.random() > 0.12]
    extra = [rng.uniform(5.0, times[-1]) for _ in range(len(times) // 12)]
    return sorted(kept + extra)


def _sidecar(lang: str, starts: list[float], **extra) -> Track:
    extra.setdefault("visible", len(starts))
    return Track(language=lang, starts=tuple(starts), path=f"/lib/ep.{lang}.srt", **extra)


def _embedded(lang: str, starts: list[float], stream: int = 0) -> Track:
    return Track(language=lang, starts=tuple(starts), visible=len(starts), stream=stream)


# -- the measure ----------------------------------------------------------------------


def test_two_releases_of_one_episode_agree():
    times = _times(1)
    assert relation(align(times, _resplit(times, 2))) == AGREE


def test_a_release_offset_of_a_second_is_harmless():
    """Sample: every pair 1 to 1.5 s apart was the same dialogue of two releases (0/8 true)."""
    times = _times(1)
    result = align(times, [t + 1.4 for t in _resplit(times, 2)])
    assert result.offset_s == pytest.approx(1.4, abs=0.3)
    assert relation(result) == AGREE


def test_a_shift_of_several_seconds_is_an_offset():
    times = _times(1)
    result = align(times, [t + 18.2 for t in _resplit(times, 2)])
    assert result.offset_s == pytest.approx(18.2, abs=0.3)
    assert relation(result) == OFFSET


def test_another_episode_is_unrelated_at_every_offset():
    assert relation(align(_times(1), _times(2))) == UNRELATED


# -- embedded track as witness --------------------------------------------------------


def test_a_sidecar_unrelated_to_the_embedded_track_is_the_culprit():
    """Boy-Girl S01E01: a .de.ass of another episode, the embedded English is the episode's."""
    de = _sidecar("de", _times(1))
    verdicts, unclear = judge_video([de], [_embedded("en", _times(2))], DURATION)
    (verdict,) = verdicts
    assert verdict.culprit is de
    assert verdict.kind == KIND_CONTENT
    assert verdict.evidence == ("embedded_disagrees",)
    assert verdict.reference.stream == 0
    assert unclear == 0


def test_a_sidecar_that_matches_the_embedded_track_is_fine():
    times = _times(1)
    de = _sidecar("de", _resplit(times, 3))
    assert judge_video([de], [_embedded("en", times)], DURATION) == ([], 0)


def test_the_track_in_the_sidecars_own_language_vouches_for_it():
    """Sample #12: the de sidecar equals the embedded de track; the en sidecar is 6 s late."""
    times = _times(1)
    de = _sidecar("de", times)
    en = _sidecar("en", [t + 6.1 for t in _resplit(times, 4)])
    verdicts, _unclear = judge_video([de, en], [_embedded("de", times)], DURATION)
    (verdict,) = verdicts
    assert verdict.culprit is en
    assert verdict.kind == KIND_MISALIGNED
    assert verdict.offset_s == pytest.approx(6.1, abs=0.3)
    assert "embedded_offset" in verdict.evidence


def test_a_sidecar_that_disagrees_with_its_own_language_track_too_says_so():
    de = _sidecar("de", _times(1))
    episode = _times(2)
    tracks = [_embedded("en", episode, 0), _embedded("de", _resplit(episode, 5), 1)]
    ((verdict,), _unclear) = judge_video([de], tracks, DURATION)
    assert verdict.evidence == ("embedded_disagrees", "embedded_own_language_disagrees")


def test_one_agreeing_track_clears_the_sidecar():
    """Two embedded tracks that disagree with each other name nobody."""
    times = _times(1)
    de = _sidecar("de", times)
    tracks = [_embedded("en", _times(2), 0), _embedded("fr", _resplit(times, 6), 1)]
    assert judge_video([de], tracks, DURATION)[0] == []


def test_embedded_tracks_that_contradict_each_other_are_no_witness():
    de = _sidecar("de", _times(1))
    tracks = [_embedded("en", _times(2), 0), _embedded("fr", _times(3), 1)]
    assert judge_video([de], tracks, DURATION) == ([], 1)


def test_two_sidecars_that_agree_are_not_judged_against_the_track():
    """Both languages agree with each other and not with the track: the track is the odd one."""
    times = _times(1)
    pair = [_sidecar("de", times), _sidecar("en", _resplit(times, 7))]
    assert judge_video(pair, [_embedded("ja", _times(2))], DURATION) == ([], 1)


def test_a_typeset_heavy_sidecar_is_not_judged():
    """Sample #26/#37: an ASS whose events are mostly signs gives no timing verdict."""
    de = _sidecar("de", _times(1, n=150), visible=420, is_ass=True)
    assert judge_video([de], [_embedded("en", _times(2))], DURATION) == ([], 0)


# -- two sidecars, the video's length as witness ---------------------------------------


def test_two_unrelated_sidecars_without_a_witness_stay_silent():
    pair = [_sidecar("de", _times(1)), _sidecar("en", _times(2))]
    assert judge_video(pair, [], DURATION) == ([], 1)


def test_a_harmless_offset_between_sidecars_is_not_even_unclear():
    times = _times(1)
    pair = [_sidecar("de", times), _sidecar("en", [t + 1.2 for t in _resplit(times, 2)])]
    assert judge_video(pair, [], DURATION) == ([], 0)


def test_the_shifted_file_is_the_one_that_runs_past_the_video_end():
    """Sample #13: en 18 s late, its last line starts 9 s after the video ended."""
    times = [*_times(1), DURATION - 7]
    de = _sidecar("de", times)
    en = _sidecar("en", [t + 18.2 for t in times])
    ((verdict,), unclear) = judge_video([de, en], [], DURATION)
    assert verdict.culprit is en
    assert verdict.reference is de
    assert verdict.kind == KIND_MISALIGNED
    assert verdict.evidence == ("sidecar_offset", "cues_past_video_end")
    assert unclear == 0


def test_an_offset_nobody_can_attribute_is_unclear():
    """Sample #9: 9.8 s apart, both end long before the video does."""
    times = _times(1, until=DURATION - 150)
    pair = [_sidecar("de", times), _sidecar("en", [t + 9.8 for t in times])]
    assert judge_video(pair, [], DURATION) == ([], 1)


def test_an_unrelated_file_that_runs_past_the_video_end_is_the_culprit():
    """Sample #24: the en file spans 3609 s of a 1420 s video."""
    de = _sidecar("de", _times(1))
    en = _sidecar("en", _times(2, n=900, until=3600))
    ((verdict,), _unclear) = judge_video([de, en], [], DURATION)
    assert verdict.culprit is en
    assert verdict.kind == KIND_CONTENT
    assert verdict.evidence == ("sidecars_disagree", "cues_past_video_end")


def test_one_stray_line_after_the_end_names_nobody():
    """A translator credit after the last scene is no evidence."""
    de = _sidecar("de", _times(1))
    en = _sidecar("en", [*_times(2), DURATION + 4])
    assert judge_video([de, en], [], DURATION) == ([], 1)


def test_both_past_the_end_names_nobody():
    de = _sidecar("de", _times(1, until=DURATION + 60))
    en = _sidecar("en", _times(2, until=DURATION + 60))
    assert judge_video([de, en], [], DURATION) == ([], 1)


def test_without_a_duration_the_pair_stays_unclear():
    de = _sidecar("de", _times(1))
    en = _sidecar("en", _times(2, n=900, until=3600))
    assert judge_video([de, en], [], None) == ([], 1)


def test_a_file_with_a_fraction_of_the_other_languages_lines_is_incomplete():
    """Sample #36 (the one true finding): 60 sign and lyric cues against 430 lines."""
    times = _times(1, n=430)
    de = _sidecar("de", times[::7][:60])
    en = _sidecar("en", times)
    ((verdict,), _unclear) = judge_video([de, en], [], DURATION)
    assert verdict.culprit is de
    assert verdict.kind == KIND_CONTENT
    assert verdict.evidence == ("far_fewer_lines",)


def test_a_dense_counterpart_does_not_make_a_normal_file_sparse():
    """Sample #35: 290 lines against 1 676 events of a karaoke-laden file."""
    times = _times(1, n=290)
    de = _sidecar("de", times)
    en = _sidecar("en", _times(2, n=1500), visible=4592)
    assert judge_video([de, en], [], DURATION)[0] == []


def test_a_file_that_stops_halfway_is_incomplete():
    de = _sidecar("de", _times(1, n=150, until=DURATION * 0.4))
    en = _sidecar("en", _times(2))
    ((verdict,), _unclear) = judge_video([de, en], [], DURATION)
    assert verdict.culprit is de
    assert verdict.evidence == ("ends_early",)


# -- the same dialogue as another episode ----------------------------------------------


def test_the_file_that_also_lies_next_to_another_episode_is_the_culprit():
    de = _sidecar("de", _times(1), twin_of="/lib/ep2.mkv")
    en = _sidecar("en", _times(2))
    ((verdict,), _unclear) = judge_video([de, en], [], DURATION)
    assert verdict.culprit is de
    assert verdict.kind == KIND_CONTENT
    assert verdict.evidence == ("sidecars_disagree", "same_dialogue_as_other_episode")


def test_a_twin_that_agrees_with_the_other_language_is_left_alone():
    """The copy that belongs here: the duplicate audit handles the other episode."""
    times = _times(1)
    pair = [_sidecar("de", times, twin_of="/lib/ep2.mkv"), _sidecar("en", _resplit(times, 2))]
    assert judge_video(pair, [], DURATION) == ([], 0)


def test_the_embedded_witness_outranks_the_length():
    """The track vouches for the file that runs past the end: nobody is named by length."""
    times = _times(1, until=DURATION + 30)
    en = _sidecar("en", times)
    de = _sidecar("de", _times(2))
    verdicts, _unclear = judge_video([de, en], [_embedded("ja", _resplit(times, 3))], DURATION)
    assert [v.culprit for v in verdicts] == [de]
    assert verdicts[0].evidence == ("embedded_disagrees",)


# -- other cuts and partial tracks ------------------------------------------------------


def _other_cut(times: list[float]) -> list[float]:
    """The same dialogue cut differently: every quarter of the episode shifted on its own."""
    quarter = len(times) // 4
    shifts = (12.0, 6.0, 0.0, -7.0)
    return sorted(t + shifts[min(i // quarter, 3)] for i, t in enumerate(times))


def test_another_cut_of_the_episode_is_not_other_content():
    """Sample #32: stretches match at +8, +4, 0 and -7.5 s. No constant offset, same episode."""
    times = _times(1)
    assert relation(align(_other_cut(times), times)) == "weak"
    de = _sidecar("de", _other_cut(times))
    assert judge_video([de], [_embedded("en", times)], DURATION) == ([], 0)


def test_a_signs_track_is_no_witness():
    """Sample #36: the video carries a 60-line 'forced narrative' track and the full one;
    the sidecar is the forced one. It must not be vouched for by its own source."""
    times = _times(1, n=430)
    signs = times[::7][:60]
    de = _sidecar("de", signs)
    en = _sidecar("en", _resplit(times, 2))
    tracks = [_embedded("de", signs, 0), _embedded("de", times, 1)]
    ((verdict,), _unclear) = judge_video([de, en], tracks, DURATION)
    assert verdict.culprit is de
    assert verdict.evidence == ("far_fewer_lines",)


def test_a_signs_only_sidecar_is_incomplete_against_the_full_embedded_track():
    """Dumbbells S01E12: 67 German sign lines, the video's own German track has 380;
    the English sidecar is another episode and must not hide that."""
    times = _times(1, n=380)
    de = _sidecar("de", times[::6][:63])
    en = _sidecar("en", _times(2))
    verdicts, _unclear = judge_video([de, en], [_embedded("de", times)], DURATION)
    by_language = {v.culprit.language: v for v in verdicts}
    assert by_language["de"].evidence == ("far_fewer_lines",)
    assert by_language["de"].reference.stream == 0
    assert by_language["en"].evidence == ("embedded_disagrees",)


def test_a_layered_sidecar_still_speaks_for_the_other_language():
    """Sample #34: de (every line twice, so no timing witness itself) and en match each
    other; the embedded track matches neither. The track is the odd one, not en."""
    times = _times(1)
    de = _sidecar("de", times, visible=len(times) * 2 + 60)
    en = _sidecar("en", _resplit(times, 2))
    assert judge_video([de, en], [_embedded("de", _times(3))], DURATION) == ([], 1)
