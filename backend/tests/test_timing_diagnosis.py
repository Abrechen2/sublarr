"""Only a reliable single offset can safely move a complete subtitle file."""

from unittest.mock import patch

import pytest

import subtitle_timing as timing
from services import reference_sync
from services.subtitle_health.apply import apply_fix
from services.subtitle_health.fixers import shift_timing
from services.subtitle_health.models import Severity
from services.subtitle_health.raw_io import md5_bytes
from tests.test_health_timing_alignment import _ctx, _detect, _sidecar
from tests.test_reference_sync import srt, times, tracks
from tests.test_subtitle_timing import _speech, _srt, _translation_of

PAL = 25 * 1001 / 24000


@pytest.mark.parametrize("factor", [PAL, 1 / PAL, 25 / 24, 24 / 25, 1.001, 1 / 1.001])
def test_clock_changed_in_a_translation_with_split_and_missing_lines(factor):
    reference = _speech()
    candidate = _translation_of([s * factor + 2.4 for s in reference])
    assert timing.align(reference, candidate).verdict == timing.UNCERTAIN
    diagnosis = timing.diagnose(reference, candidate)
    assert diagnosis.kind == "drift"
    assert diagnosis.match > 0.8
    ((start, scale, shift),) = diagnosis.segments
    assert start == 0
    assert scale == pytest.approx(1 / factor, abs=1e-4)
    assert shift == pytest.approx(-2.4 / factor, abs=0.1)


@pytest.mark.parametrize("fraction", [0.1, 0.25, 0.5, 0.75, 0.9])
def test_cut_boundaries_are_in_candidate_time(fraction):
    reference = _speech(n=160)
    cut = int(fraction * len(reference))
    candidate = [t + (6 if i >= cut else 0) for i, t in enumerate(reference)]
    assert timing.align(reference, candidate).verdict == timing.UNCERTAIN
    diagnosis = timing.diagnose(reference, candidate)
    assert diagnosis.kind == "cut"
    assert diagnosis.segments == ((0, 1, 0), (candidate[cut], 1, -6))
    assert diagnosis.match == 1


def test_repeated_timing_cannot_justify_an_automatic_shift():
    ticks = list(range(20, 750, 5))
    candidate = [t + 3 for t in ticks]
    assert timing.align(ticks, candidate).verdict == timing.UNCERTAIN
    assert timing.diagnose(ticks, candidate).segments == ()


def test_offset_sign_and_single_vote_per_reference_line():
    reference = _speech()
    candidate = [s + 7.34 for s in reference]
    result = timing.diagnose(reference, candidate)
    assert result.kind == "offset"
    assert result.segments == ((0, 1, -7.34),)
    assert result.match == 1
    doubled = [s + d for s in reference for d in (0, 0.01)]
    assert timing.diagnose(doubled, candidate).match <= 1


@pytest.mark.parametrize("bad", [[], [3] * 60, [float("inf")] * 60, [1, 2] * 50, [0] * 6001])
def test_no_proposal_for_invalid_or_insufficient_data(bad):
    assert timing.diagnose(_speech(), bad) == timing.Diagnosis("uncertain", (), 0.0)


@pytest.mark.parametrize("mode", ["drift", "cut"])
def test_health_and_repair_never_quarantine_or_shift_a_recoverable_track(tmp_path, mode):
    reference = _speech()
    candidate = (
        [t * PAL for t in reference]
        if mode == "drift"
        else [t + (6 if i >= 60 else 0) for i, t in enumerate(reference)]
    )
    track = _sidecar(tmp_path, ".de.srt", _srt(candidate))
    ctx = _ctx(tmp_path, track)
    embedded = timing.Reference(reference, True, "embedded")
    [issue] = _detect(ctx, embedded)
    assert issue.severity == Severity.SUSPICIOUS
    assert issue.suggested_fix is None
    assert mode in issue.snippets[0]
    # A previous scan may have suggested a shift or quarantine on the same bytes.
    stale = {
        **issue.to_dict(),
        "status": "open",
        "suggested_fix": "quarantine_wrong_sidecar",
        "raw_hash": md5_bytes(track.raw),
    }
    with (
        patch("subtitle_timing.find_reference", return_value=embedded),
        patch("services.subtitle_health.store.get_finding", return_value=stale),
        patch("services.suspect_sidecars.quarantine_wrong_sidecar") as quarantine,
        patch.object(shift_timing, "backup_sidecar") as backup,
    ):
        assert not apply_fix(7, "quarantine_wrong_sidecar")["changed"]
        assert not shift_timing.apply_to_sidecar(track.path, ctx.video_path)["changed"]
        quarantine.assert_not_called()
        backup.assert_not_called()


@pytest.mark.parametrize("mode", ["drift", "cut"])
def test_rejected_sync_goes_to_review_if_an_embedded_track_explains_it(mode):
    original = times()
    candidate = (
        [t * PAL for t in original]
        if mode == "drift"
        else [t + (60 if i >= 25 else 0) for i, t in enumerate(original)]
    )
    with pytest.raises(reference_sync.ReviewRequiredError):
        reference_sync.plan(srt(candidate), "srt", tracks(original), 900)


def test_large_verified_reference_shift_still_supported():
    original = times()
    fixed, shift = reference_sync.plan(
        srt(original), "srt", tracks([t - 150 for t in original]), 900
    )
    assert shift == -149980
    assert fixed == reference_sync.retime(srt(original), "srt", shift, 900)


def test_safe_shift_preserves_format_and_refuses_clipping():
    raw = b"1\r\n00:00:02,200 --> 00:00:04,250\r\n<i>Text</i>\r\n\r\n"
    assert timing.shift_content(raw, 1) == raw.replace(b"02,", b"01,").replace(b"04,", b"03,")
    assert timing.shift_content(raw, 3) is None


def test_only_confirmed_current_mismatch_can_be_quarantined(tmp_path):
    track = _sidecar(tmp_path, ".de.srt", _srt(_speech(seed=23)))
    context = _ctx(tmp_path, track)
    embedded = timing.Reference(_speech(), True, "embedded")
    [issue] = _detect(context, embedded)
    current = {**issue.to_dict(), "status": "open", "raw_hash": md5_bytes(track.raw)}
    with (
        patch("subtitle_timing.find_reference", return_value=embedded),
        patch("services.subtitle_health.store.get_finding", return_value=current),
        patch("services.subtitle_health.store.mark_finding"),
        patch(
            "services.suspect_sidecars.quarantine_wrong_sidecar", return_value=True
        ) as quarantine,
    ):
        assert apply_fix(7, "quarantine_wrong_sidecar")["changed"]
        quarantine.assert_called_once()
        current["raw_hash"] = "stale"
        assert not apply_fix(7, "quarantine_wrong_sidecar")["changed"]
        quarantine.assert_called_once()


def test_reference_does_not_authorise_a_shift_during_concurrent_edit(tmp_path):
    reference = _speech()
    track = _sidecar(tmp_path, ".de.srt", _srt(_translation_of(reference, offset=6)))
    context = _ctx(tmp_path, track)

    def change_file(*_):
        from pathlib import Path

        Path(track.path).write_bytes(b"edited")
        return timing.Reference(reference, True, "embedded")

    with (
        patch("subtitle_timing.find_reference", side_effect=change_file),
        patch.object(shift_timing, "backup_sidecar", return_value=None) as backup,
    ):
        assert not shift_timing.apply_to_sidecar(track.path, context.video_path)["changed"]
        backup.assert_not_called()


@pytest.mark.parametrize("seed,cut", [(35, 16), (26, 144), (2, 40), (5, 40)])
def test_cut_wins_over_a_majority_match_and_chance_matches(seed, cut):
    reference = _speech(n=160, seed=seed)
    candidate = [t + (6 if i >= cut else 0) for i, t in enumerate(reference)]
    assert timing.diagnose(reference, candidate).segments == ((0, 1, 0), (candidate[cut], 1, -6))


def test_large_shift_is_only_offered_by_verified_reference_rescue():
    reference = _speech()
    candidate = [t + 150 for t in reference]
    assert timing.align(reference, candidate).verdict == timing.UNCERTAIN


def test_custom_drift_with_missing_last_line_does_not_trigger_quarantine():
    reference = _speech(seed=3)
    candidate = [t * 1.04 + 24 for t in _translation_of(reference, seed=174)]
    assert timing.diagnose(reference, candidate).kind == "drift"


def test_sweep_does_not_move_manually_timed_subtitles():
    from services.subtitle_health import sweep

    finding = {
        "id": 1,
        "suggested_fix": "shift_timing",
        "target_kind": "sidecar",
        "target_path": "example.de.srt",
    }
    with (
        patch.object(sweep, "_is_stable", return_value=True),
        patch.object(sweep, "is_suspect_sidecar", return_value=False),
        patch("db.quality.is_user_modified", return_value=True),
        patch.object(sweep, "apply_fix") as apply,
    ):
        sweep._repair_timing([finding], "example.mp4")
        apply.assert_not_called()


def test_multiple_edits_need_distinct_timing_changes():
    reference = _speech()
    candidate = [
        t + (6 if i >= 60 else 0) + (4 if i >= 180 else 0) for i, t in enumerate(reference)
    ]
    assert timing.diagnose(reference, candidate).segments == (
        (0, 1, 0),
        (candidate[60], 1, -6),
        (candidate[180], 1, -10),
    )


@pytest.mark.parametrize("cut", [8, 9, 231, 232])
@pytest.mark.parametrize("seed", [1, 4])
def test_short_first_or_last_scene_can_veto_the_majority_shift(seed, cut):
    reference = _speech(n=240, seed=seed)
    candidate = [t + (4 if i < cut else 10) for i, t in enumerate(reference)]
    result = timing.diagnose(reference, candidate)
    assert result.kind == "cut" and not result.segments and result.review_starts
    assert timing.align(reference, candidate).review_kind == "cut"
