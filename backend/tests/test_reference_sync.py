import random
from types import SimpleNamespace
from unittest.mock import patch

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
