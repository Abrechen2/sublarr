"""Audio-track cleanup: which tracks go, and that nothing goes unless it is safe."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from services import audio_cleanup as ac

KEEP = frozenset({"de", "en", "ja", "zh", "ko"})


def _audio(index, lang, *, original=False, title=""):
    tags = {}
    if lang is not None:
        tags["language"] = lang
    if title:
        tags["title"] = title
    return {
        "index": index,
        "codec_type": "audio",
        "codec_name": "aac",
        "channels": 2,
        "tags": tags,
        "disposition": {"original": 1 if original else 0},
    }


def _plan(*streams, keep=KEEP):
    return ac.plan_streams("/media/a.mkv", [{"codec_type": "video", "index": 0}, *streams], keep)


def _removed(plan):
    return sorted(t.stream_index for t in plan.removals)


def test_tracks_of_other_languages_go():
    plan = _plan(_audio(1, "jpn"), _audio(2, "ger"), _audio(3, "fre"), _audio(4, "spa"))
    assert _removed(plan) == [3, 4]
    assert not plan.blocked


def test_three_letter_codes_match_the_two_letter_keep_list():
    plan = _plan(_audio(1, "zho"), _audio(2, "kor"), _audio(3, "eng"), _audio(4, "rus"))
    assert _removed(plan) == [4]


def test_an_unknown_language_stays():
    plan = _plan(_audio(1, "jpn"), _audio(2, "und"), _audio(3, None), _audio(4, "fre"))
    assert _removed(plan) == [4]


def test_the_original_track_stays_whatever_its_language():
    plan = _plan(_audio(1, "eng"), _audio(2, "tha", original=True), _audio(3, "fre"))
    assert _removed(plan) == [3]


def test_a_video_without_a_kept_language_is_left_alone():
    plan = _plan(_audio(1, "rus"), _audio(2, "fre"))
    assert _removed(plan) == []
    assert plan.blocked == "no_track_of_a_kept_language"


def test_an_empty_keep_list_removes_nothing():
    plan = _plan(_audio(1, "jpn"), _audio(2, "fre"), keep=frozenset())
    assert _removed(plan) == []
    assert plan.blocked == "no_keep_languages"


def test_a_video_without_audio_is_blocked():
    assert _plan().blocked == "no_audio"


def test_the_last_track_is_never_removed():
    plan = _plan(_audio(1, "fre"))
    assert _removed(plan) == []


@pytest.fixture
def item(tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    video = tmp_path / "a.mkv"
    video.write_bytes(b"x" * 10)
    return {"file_path": str(video)}


def _probe(*streams):
    return lambda video, use_cache=True: {"streams": list(streams)}


def test_a_dry_run_never_remuxes(item):
    streams = [_audio(1, "jpn"), _audio(2, "fre")]
    with (
        patch.object(ac.sweep, "_probe", _probe(*streams)),
        patch("remux.remove_audio_streams") as remux,
    ):
        result = ac.apply_plan(item, dry_run=True)
    assert result.status == "dry_run" and result.plan.removals
    remux.assert_not_called()


def test_a_real_run_is_refused_while_the_setting_is_off(item, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "audio_cleanup_allow_remove", False, raising=False)
    with pytest.raises(ac.AudioCleanupRefusedError):
        ac.apply_plan(item, dry_run=False)


@pytest.fixture
def allowed(monkeypatch):
    from config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "audio_cleanup_allow_remove", True, raising=False)
    monkeypatch.setattr(s, "audio_cleanup_keep_languages", ["de", "en", "ja"], raising=False)
    monkeypatch.setattr(s, "foreign_track_min_file_age_s", 0, raising=False)


def test_a_real_run_removes_exactly_the_planned_tracks(item, allowed):
    streams = [_audio(1, "jpn"), _audio(2, "fre"), _audio(3, "spa")]
    with (
        patch.object(ac.sweep, "_probe", _probe(*streams)),
        patch("remux.remove_audio_streams", return_value="/trash/x.bak") as remux,
    ):
        result = ac.apply_plan(item, dry_run=False)
    assert result.status == "ok" and result.removed == 2
    assert remux.call_args.args[1] == [2, 3]


def test_a_changed_layout_between_plan_and_remux_removes_nothing(item, allowed):
    first = [_audio(1, "jpn"), _audio(2, "fre")]
    second = [_audio(1, "fre"), _audio(2, "jpn")]
    probes = iter([first, second])
    with (
        patch.object(ac.sweep, "_probe", lambda v, use_cache=True: {"streams": next(probes)}),
        patch("remux.remove_audio_streams") as remux,
    ):
        result = ac.apply_plan(item, dry_run=False)
    assert result.status == "skipped" and result.detail == "streams_changed"
    remux.assert_not_called()


def test_a_video_outside_the_library_is_not_touched(item, allowed, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", "/elsewhere", raising=False)
    with (
        patch.object(ac.sweep, "_probe", _probe(_audio(1, "jpn"), _audio(2, "fre"))),
        patch("remux.remove_audio_streams") as remux,
    ):
        result = ac.apply_plan(item, dry_run=False)
    assert result.status == "failed"
    remux.assert_not_called()


# --- the remux layer -----------------------------------------------------------------------


def _info(audio, subs=1):
    streams = [{"codec_type": "video", "duration": "100"}]
    streams += [{"codec_type": "audio"}] * audio + [{"codec_type": "subtitle"}] * subs
    return {"streams": streams, "format": {"duration": "100"}}


def _verify(orig, new, n, tmp_path):
    from remux import _verify as verify

    a, b = tmp_path / "o.mkv", tmp_path / "n.mkv"
    a.write_bytes(b"x" * 1000)
    b.write_bytes(b"x" * 900)
    with patch("remux._probe", side_effect=[orig, new]):
        verify(str(a), str(b), n_removed=n, kind="audio")


def test_the_remux_check_accepts_exactly_the_removed_audio(tmp_path):
    _verify(_info(4), _info(2), 2, tmp_path)


def test_the_remux_check_refuses_a_wrong_audio_count(tmp_path):
    from remux import RemuxVerificationError

    with pytest.raises(RemuxVerificationError):
        _verify(_info(4), _info(1), 2, tmp_path)


def test_the_remux_check_refuses_to_leave_no_audio(tmp_path):
    from remux import RemuxVerificationError

    with pytest.raises(RemuxVerificationError):
        _verify(_info(2), _info(0), 2, tmp_path)


def test_the_remux_check_refuses_lost_subtitles(tmp_path):
    from remux import RemuxVerificationError

    with pytest.raises(RemuxVerificationError):
        _verify(_info(3, subs=2), _info(2, subs=1), 1, tmp_path)


def test_mkvmerge_gets_the_audio_flag():
    from remux import _remux_mkvmerge

    with (
        patch("remux.subprocess.run") as run,
        patch("remux._media_slot"),
        patch("utils.io_timeout.compute_io_timeout", return_value=10),
    ):
        run.return_value.returncode = 0
        _remux_mkvmerge("/m/a.mkv", [2, 3], "/m/out.mkv", kind="audio")
    cmd = run.call_args.args[0]
    assert "--audio-tracks" in cmd and "--subtitle-tracks" not in cmd
    assert cmd[cmd.index("--audio-tracks") + 1] == "!2,3"


# --- the routes ----------------------------------------------------------------------------


def test_the_run_route_answers_409_while_the_setting_is_off(client, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "audio_cleanup_allow_remove", False, raising=False)
    with patch("services.embedded_sweep.list_videos", return_value=[]):
        resp = client.post(
            "/api/v1/repair/audio-cleanup/run", json={"dry_run": False, "acknowledge_risk": True}
        )
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "remove_disabled"


def test_the_status_route_names_the_keep_list(client):
    resp = client.get("/api/v1/repair/audio-cleanup/status")
    assert resp.status_code == 200
    assert {"de", "en", "ja", "zh", "ko"} <= set(resp.get_json()["keep_languages"])


def test_the_setting_is_off_by_default():
    from config_settings import UISettings

    assert UISettings.model_fields["audio_cleanup_allow_remove"].default is False


def test_the_remux_check_accepts_a_container_that_shrinks_to_the_real_video_end(tmp_path):
    """Subtitles outlast the video (1560 s container, 1420 s of picture): nothing is lost."""
    from remux import _verify as verify

    a, b = tmp_path / "o.mkv", tmp_path / "n.mkv"
    a.write_bytes(b"x" * 1000)
    b.write_bytes(b"x" * 900)
    with (
        patch("remux._probe", side_effect=[_info(4), _info(2)]),
        patch("remux._video_duration", side_effect=[1560.0, 1420.0]),
        patch("remux._has_stream_duration", return_value=False),
    ):
        verify(str(a), str(b), n_removed=2, kind="audio")


def test_the_remux_check_still_refuses_a_cut_audio_remux(tmp_path):
    from remux import RemuxVerificationError
    from remux import _verify as verify

    a, b = tmp_path / "o.mkv", tmp_path / "n.mkv"
    a.write_bytes(b"x" * 1000)
    b.write_bytes(b"x" * 900)
    with (
        patch("remux._probe", side_effect=[_info(4), _info(2)]),
        patch("remux._video_duration", side_effect=[1560.0, 900.0]),
        patch("remux._has_stream_duration", return_value=False),
        pytest.raises(RemuxVerificationError),
    ):
        verify(str(a), str(b), n_removed=2, kind="audio")
