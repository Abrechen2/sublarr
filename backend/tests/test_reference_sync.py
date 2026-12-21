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


@pytest.mark.parametrize("protected,backup", [(False, True), (True, True), (False, False)])
def test_auto_sync_rejected_shift(tmp_path, protected, backup):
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
        patch("db.quality.is_user_modified", return_value=protected),
        patch("services.foreign_tracks.sidecars.vouch_before_rewrite"),
        patch("services.foreign_tracks.sidecars.carry_origin_after_rewrite"),
        patch("services.sync_engines.events.write_sync_job_run") as audit,
        patch("services.subtitle_versions.backup_before_change", return_value=str(original)),
        patch("services.suspect_sidecars.quarantine_wrong_sidecar") as quarantine,
    ):
        if protected or not backup:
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
