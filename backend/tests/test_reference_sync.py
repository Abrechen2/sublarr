import random
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from services import reference_sync as sync
from services.subtitle_automation_runner import SubtitleAutomationRunner
from services.video_sync import SyncSanityThresholdError, SyncShiftRejectedError


def times(seed=12):
    r = random.Random(seed)
    t = 200
    values = []
    for _ in range(125):
        t += r.uniform(1, 7)
        values.append(t)
    return values


def speech(starts):
    """A voice-detection mask that is active shortly after every line start."""
    mask = np.zeros(int((max(starts) + 60) * 100), dtype=bool)
    for t in starts:
        mask[int(t * 100) : int((t + 0.8) * 100)] = True
    return mask


def tracks(a):
    return [
        SimpleNamespace(language=l, starts=[t + jitter for t in a])
        for l, jitter in (("en", 0), ("ja", 0.04))
    ]


def srt(starts):
    def stamp(t):
        m, s = divmod(t, 60)
        return f"00:{int(m):02}:{s:06.3f}".replace(".", ",")

    return "".join(
        f"{i}\r\n{stamp(t)} --> {stamp(t + 1)}\r\nWir gehen nach Hause!\r\n\r\n"
        for i, t in enumerate(starts, 1)
    ).encode()


def test_no_cross_episode_or_periodic_alignment():
    a = times()
    assert sync.consensus(a, tracks(times(19))) is None
    assert sync.consensus(a, tracks(a)[:1] * 2) is None
    assert sync.consensus(a, [tracks(a)[0], tracks([t + 3 for t in a])[1]]) is None
    evenly = list(range(100, 700, 4))
    assert sync.consensus(evenly, tracks(evenly)) is None
    assert (
        sync.consensus(a, tracks([t + 59 if i > 90 else t + 60 for i, t in enumerate(a)])) is None
    )


def test_ass_byte_preservation_and_underflow():
    raw = b"[Events]\r\nDialogue: 0,0:01:02.03,0:01:04.25,Default,,0,0,0,,{\\i1}Hi\\Nthere\r\n"
    assert sync.retime(raw, "ass", -60000, 50) == raw.replace(b"0:01:", b"0:00:")
    with pytest.raises(sync.ReviewRequiredError):
        sync.retime(raw, "ass", -63000, 100)


def test_lost_times_need_reviewed_ranges():
    raw = b"1\n00:00:00,000 --> 00:00:00,000\nHallo\n"
    raw += srt([2])
    with pytest.raises(sync.ReviewRequiredError):
        sync.retime(raw, "srt", 61000, 100)
    assert b"00:00:04,000 --> 00:00:06,000" in sync.retime(
        raw, "srt", 61000, 100, prefix=[(4000, 6000)]
    )
    with pytest.raises(sync.ReviewRequiredError):
        sync.retime(raw, "srt", 61000, 100, prefix=[(4000, 66000)])


@pytest.mark.parametrize(
    "protected,backup,enabled",
    [(False, True, True), (True, True, True), (False, False, True), (False, True, False)],
)
def test_auto_sync_rejected_shift(tmp_path, protected, backup, enabled):
    video = tmp_path / "Film.mkv"
    video.touch()
    side = tmp_path / "Film.de.srt"
    data = srt(times())
    side.write_bytes(data)
    original = tmp_path / "copy"
    original.write_bytes(data if backup else b"old")
    with (
        patch(
            "services.video_sync.sync_with_ffsubsync",
            side_effect=SyncShiftRejectedError("large", 56000),
        ),
        patch("services.language_agreement_audit.already_aligned", return_value=False),
        patch(
            "services.agreement_tracks.embedded_tracks",
            return_value=(tracks([t - 111 for t in times()]), False),
        ),
        patch("subtitle_plausibility.video_duration_s", return_value=900),
        patch(
            "config.get_settings", return_value=SimpleNamespace(auto_sync_reference_repair=enabled)
        ),
        patch("db.quality.is_user_modified", return_value=protected),
        patch("services.foreign_tracks.sidecars.vouch_before_rewrite"),
        patch("services.foreign_tracks.sidecars.carry_origin_after_rewrite"),
        patch("services.sync_engines.events.write_sync_job_run") as audit,
        patch("services.subtitle_versions.backup_before_change", return_value=str(original)),
        patch("services.suspect_sidecars.quarantine_wrong_sidecar") as quarantine,
    ):
        if protected or not backup or not enabled:
            with pytest.raises(SyncSanityThresholdError):
                SubtitleAutomationRunner._auto_sync(None, str(side), str(video))
            assert side.read_bytes() == data
            audit.assert_not_called()
        else:
            SubtitleAutomationRunner._auto_sync(None, str(side), str(video))
            assert side.read_bytes() == sync.retime(data, "srt", -110980, 900)
            assert audit.call_args.kwargs["backup_path"] == str(original)
            audit.assert_called_once()
        quarantine.assert_not_called()


def test_one_match_is_held_without_automatic_write_or_quarantine():
    with pytest.raises(sync.ReviewRequiredError):
        sync.plan(srt(times()), "srt", tracks([t - 111 for t in times()])[:1], 900)
    assert sync.plan(srt(times()), "srt", tracks(times(19)), 900) is None


def _rejected_sync(side, video, **extra):
    """Run the runner's auto-sync against a large rejected shift."""
    from contextlib import ExitStack

    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "services.video_sync.sync_with_ffsubsync",
                side_effect=SyncShiftRejectedError("large", 56000),
            )
        )
        stack.enter_context(
            patch("services.language_agreement_audit.already_aligned", return_value=False)
        )
        stack.enter_context(patch("subtitle_plausibility.video_duration_s", return_value=900))
        stack.enter_context(patch("db.quality.is_user_modified", return_value=False))
        for target, value in extra.items():
            stack.enter_context(patch(target, value))
        quarantine = stack.enter_context(
            patch("services.suspect_sidecars.quarantine_wrong_sidecar")
        )
        try:
            SubtitleAutomationRunner._auto_sync(None, str(side), str(video))
        except Exception as exc:  # noqa: BLE001 — the caller inspects the outcome
            return exc, quarantine
        return None, quarantine


def test_unread_tracks_retry_later_and_then_reach_the_quarantine(tmp_path):
    """#123: eight uncached embedded tracks spend the budget of six.

    The first pass has no verdict yet and must stay retryable; once the cache
    is filled, a sidecar no reference vouches for goes to the quarantine check.
    """
    from services import agreement_tracks
    from services.subtitle_automation_runner import _TERMINAL_SYNC_ERRORS

    video = tmp_path / "Show - 01.mkv"
    video.touch()
    side = tmp_path / "Show - 01.de.srt"
    side.write_bytes(srt(times()))
    streams = [{"sub_index": i, "codec": "ass", "lang": "eng"} for i in range(8)]
    extracted = []

    def extract(path, index, codec):
        extracted.append(index)
        return b""  # unreadable track: cached as "no witness"

    fakes = {
        "services.agreement_tracks.video_stamp": lambda video: (str(video), 1, 1),
        "services.agreement_tracks.text_streams": lambda stamp: streams,
        "services.subtitle_health.raw_io.extract_track_raw": extract,
    }
    agreement_tracks._lines_cache.clear()
    try:
        first, quarantine = _rejected_sync(side, video, **fakes)
        assert len(extracted) == 6
        assert first is not None and not isinstance(first, _TERMINAL_SYNC_ERRORS), (
            "a pending reference scan must not close the row for good"
        )
        quarantine.assert_not_called()

        second, quarantine = _rejected_sync(side, video, **fakes)
        assert len(extracted) == 8
        assert isinstance(second, SyncShiftRejectedError)
        quarantine.assert_called_once()
    finally:
        agreement_tracks._lines_cache.clear()


def _probe_fails(*_args):
    raise OSError("probe")


def test_a_failing_reference_check_still_reaches_the_quarantine(tmp_path):
    """#123: a rescue that cannot decide leaves the pre-rc.4 path in place."""
    video = tmp_path / "Show - 01.mkv"
    video.touch()
    side = tmp_path / "Show - 01.de.srt"
    side.write_bytes(srt(times()))

    exc, quarantine = _rejected_sync(
        side, video, **{"services.reference_sync.rescue": _probe_fails}
    )
    assert isinstance(exc, SyncShiftRejectedError)
    quarantine.assert_called_once()


@pytest.mark.parametrize(
    "case",
    [
        "aligned",
        "cut",
        "drift",
        "conflict",
        "unrelated",
        "missing",
        "pending",
        "shift",
        "approved",
        "both",
        "changed",
        "video_changed",
        "over_limit",
        "one_reference",
        "disagreement",
        "preview",
        "small_scale",
        "speech_conflict",
        "speech_veto_aligned",
        "protected_offset",
        "video_replaced_offset",
        "zero_offset",
    ],
)
def test_scale_rejection_checks_the_original_before_reporting_failure(tmp_path, case):
    """The rejected tool output is never evidence for changing or quarantining a file."""
    video, side = tmp_path / "test.mkv", tmp_path / "test.de.srt"
    video.touch()
    starts = times()
    original = srt(starts)
    side.write_bytes(original)
    refs = tracks(starts)
    if case == "cut":
        refs = tracks([t if i < 95 else t + 5 for i, t in enumerate(starts)])
    elif case == "drift":
        refs = tracks([t * 25 / 24 for t in starts])
    elif case == "conflict":
        refs[1].starts = [t + 3 for t in starts]
    elif case == "unrelated":
        refs = tracks(times(42))
    elif case == "missing":
        refs = []
    elif case in (
        "shift",
        "approved",
        "over_limit",
        "one_reference",
        "disagreement",
        "speech_conflict",
    ):
        refs = tracks([t - 5 for t in starts])
        if case == "one_reference":
            refs = refs[:1]
        elif case == "disagreement":
            # A third usable witness should veto a repair even when it
            # lacks enough exact matches to vote in the stricter estimator.
            refs.append(
                SimpleNamespace(
                    language="fr", starts=[t + 3 for i, t in enumerate(starts) if i % 4]
                )
            )

    if case == "disagreement":
        with pytest.raises(sync.ReviewRequiredError, match="conflicting"):
            sync.plan(original, "srt", refs, 900)

    def witnesses(*args):
        if case == "changed":
            side.write_bytes(b"edited")
        elif case == "video_changed":
            video.write_bytes(b"new")
        return refs, case == "pending"

    from services import sync_write
    from services.subtitle_versions import backup_before_change

    def snapshot(*args):
        if case == "approved":
            assert sync_write._publication.locked()
        return backup_before_change(*args)

    scale = "0.999" if case == "small_scale" else "1.042"
    if case in {"protected_offset", "video_replaced_offset", "zero_offset"}:
        scale = "1.000"
    measured = {"zero_offset": 0, "both": 75}.get(case, 12)
    output = SimpleNamespace(
        returncode=0,
        stdout="",
        stderr=(f"offset seconds: {measured}.000\nframerate scale factor: {scale}\n"),
    )

    def measure(*args):
        if case == "video_replaced_offset":
            video.write_bytes(b"edited")
        if case == "speech_conflict":
            return output, speech(starts)
        if case == "speech_veto_aligned":
            return output, speech([t + 4 for t in starts])
        return output, None

    settings = SimpleNamespace(
        sync_sanity_threshold_ms=4000 if case == "over_limit" else 45000,
        auto_sync_reference_repair=case
        in {"approved", "over_limit", "one_reference", "disagreement", "speech_conflict"},
    )
    with (
        patch("services.video_sync.shutil.which", return_value="/usr/bin/ffsubsync"),
        patch("services.sync_evidence.measure", side_effect=measure),
        patch(
            "services.video_sync.segment_sync_fallback",
            side_effect=AssertionError("unapproved segment rewrite")
            if case == "small_scale"
            else None,
            return_value=None,
        ),
        patch("services.subtitle_versions.backup_before_change", side_effect=snapshot),
        patch("subtitle_plausibility.file_overruns_video", return_value=None),
        patch("subtitle_plausibility.video_duration_s", return_value=900),
        patch("services.agreement_tracks.embedded_tracks", side_effect=witnesses),
        patch("config.get_settings", return_value=settings),
        patch("db.quality.is_user_modified", return_value=case == "protected_offset"),
        patch("services.foreign_tracks.sidecars.vouch_before_rewrite"),
        patch("services.foreign_tracks.sidecars.carry_origin_after_rewrite"),
        patch("services.video_sync.vouch_before_rewrite"),
        patch("services.sync_engines.events.write_sync_job_run") as audit,
        patch("services.video_sync._fire_after_sync_trigger") as trigger,
        patch("services.suspect_sidecars.quarantine_wrong_sidecar") as quarantine,
    ):

        def run():
            SubtitleAutomationRunner._auto_sync(None, str(side), str(video))

        if case == "preview":
            from services.video_sync import sync_with_ffsubsync

            with pytest.raises(SyncSanityThresholdError, match="framerate scale"):
                sync_with_ffsubsync(str(side), str(video), preview_id="test", automatic=True)
        elif case in {"aligned", "both", "small_scale", "zero_offset"}:
            run()
            audit.assert_called_once()
            assert audit.call_args.kwargs["status"] == "skipped"
            assert audit.call_args.kwargs["reason"] == "already_aligned"
        elif case == "approved":
            run()
            assert side.read_bytes() == sync.retime(original, "srt", -4980, 900)
            audit.assert_called_once()
            assert audit.call_args.args[3] > 0
        elif case == "pending":
            with pytest.raises(sync.ReferencePendingError):
                run()
        else:
            with pytest.raises(SyncSanityThresholdError, match="review"):
                run()
        if case != "approved":
            assert side.read_bytes() == (b"edited" if case == "changed" else original)
        quarantine.assert_not_called()
        trigger.assert_not_called()


@pytest.mark.parametrize(
    "offset,manual,changed",
    [
        (0, False, False),
        (-60, False, False),
        (99, False, False),
        (100, False, True),
        (-60, True, True),
    ],
)
def test_automatic_sync_avoids_insignificant_rewrites(tmp_path, offset, manual, changed):
    from services.video_sync import sync_with_ffsubsync

    video, side = tmp_path / "test.mkv", tmp_path / "test.de.srt"
    video.touch()
    original = srt(times())
    if not offset:
        # A non-displaying cue is not writable but requires no rewrite here.
        original += b"135\n00:14:00,000 --> 00:14:00,000\nHeading\n\n"
    side.write_bytes(original)
    out = SimpleNamespace(returncode=0, stderr=f"offset seconds: {offset / 1000:.3f}", stdout="")
    with (
        patch("services.video_sync.shutil.which", return_value="ffsubsync"),
        patch("services.sync_evidence.measure", return_value=(out, None)),
        patch("subtitle_plausibility.file_overruns_video", return_value=None),
        patch("db.quality.is_user_modified", return_value=False),
        patch("services.video_sync.vouch_before_rewrite"),
        patch("services.video_sync.carry_origin_after_rewrite"),
        patch("services.video_sync._fire_after_sync_trigger") as trigger,
        patch("services.sync_engines.events.write_sync_job_run") as audit,
    ):
        result = sync_with_ffsubsync(str(side), str(video), automatic=not manual)
        assert trigger.called == changed
        assert audit.call_args.kwargs["status"] == ("ok" if changed else "skipped")
        assert (side.read_bytes() != original) == changed
        if changed:
            assert Path(result["backup_path"]).read_bytes() == original
        else:
            assert result["shift_ms"] == 0 and not list(tmp_path.rglob("*.bak*"))
