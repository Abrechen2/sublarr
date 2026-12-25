"""Destructive remux plans must still describe the file at the time of the swap."""

import errno
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest

import remux
from remux.backup_cleanup import restore_backup_file

_STREAMS = {
    "streams": [
        {"index": 0, "codec_type": "video"},
        {"index": 1, "codec_type": "audio"},
        {"index": 2, "codec_type": "subtitle", "tags": {"language": "ger"}},
        {"index": 3, "codec_type": "subtitle", "tags": {"language": "jpn"}},
    ]
}


def _replace_video(video):
    before = video.stat()
    incoming = video.with_suffix(".incoming")
    incoming.write_bytes(b"new")
    os.utime(incoming, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(incoming, video)


@pytest.mark.parametrize("by_index", [False, True])
def test_import_after_probe_cannot_apply_indices_to_replacement(tmp_path, by_index):
    video = tmp_path / "episode.mkv"
    video.write_bytes(b"old")

    def read(path, use_cache):
        assert use_cache is False
        _replace_video(video)
        return _STREAMS

    with (
        patch("ass_utils.run_ffprobe", side_effect=read) as probe,
        patch("remux._detect_backend") as backend,
        pytest.raises(remux.RemuxError, match="changed"),
    ):
        if by_index:
            remux.remove_subtitle_streams_by_index(str(video), [1])
        else:
            remux.remove_foreign_subtitle_streams(video_path=str(video), target_languages={"ger"})
    probe.assert_called_once()
    backend.assert_not_called()
    assert video.read_bytes() == b"new"


@pytest.mark.parametrize("audio", [False, True])
def test_import_during_backup_preserves_both_files(tmp_path, audio):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    bak = tmp_path / "copy.bak"

    def backup(*_):
        bak.write_bytes(video.read_bytes())
        _replace_video(video)
        return str(bak)

    with (
        patch("remux._remux_ffmpeg"),
        patch("remux._verify"),
        patch("remux._make_backup", side_effect=backup),
        pytest.raises(remux.RemuxError, match="changed"),
    ):
        if audio:
            remux.remove_audio_streams(str(video), [1])
        else:
            remux.remove_subtitle_streams(str(video), [(3, 1)])
    assert video.read_bytes() == b"new"
    assert bak.read_bytes() == b"old"
    assert set(tmp_path.iterdir()) == {video, bak}


def test_by_index_uses_ffmpeg_for_mp4_and_global_indices(tmp_path):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    with (
        patch("ass_utils.run_ffprobe", return_value=_STREAMS) as probe,
        patch("remux._remux_ffmpeg") as ffmpeg,
        patch("remux._remux_mkvmerge") as mkvmerge,
        patch("remux._verify"),
        patch("remux._make_backup", return_value="backup"),
    ):
        assert remux.remove_subtitle_streams_by_index(str(video), [1]) == "backup"
    probe.assert_called_once_with(str(video), use_cache=False)
    assert ffmpeg.call_args.args[1] == [3]
    mkvmerge.assert_not_called()


def test_failed_swap_does_not_leave_hardlink_blocking_retry(tmp_path):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    with (
        patch("remux._remux_ffmpeg"),
        patch("remux._verify"),
        patch("remux.os.replace", side_effect=PermissionError("busy")),
        pytest.raises(PermissionError),
    ):
        remux.remove_subtitle_streams(str(video), [(3, 1)], trash_dir=str(tmp_path))
    assert video.read_bytes() == b"old"
    assert video.stat().st_nlink == 1
    assert not list(tmp_path.rglob("*.bak"))


def test_copy_with_full_backup_mount_cleans_only_current_reservation(tmp_path):
    video = tmp_path / "episode.mkv"
    video.write_bytes(b"original")
    prior = Path(remux._make_backup(str(video), False, str(tmp_path)))

    def full(_src, dest):
        Path(dest).write_bytes(b"part")
        raise OSError(errno.ENOSPC, "disk full")

    with (
        patch("remux._link_backup", return_value=None),
        patch("remux.shutil.copy2", side_effect=full),
        pytest.raises(remux.RemuxError, match="disk full"),
    ):
        remux._make_backup(str(video), False, str(tmp_path))
    assert video.read_bytes() == prior.read_bytes() == b"original"
    assert list(tmp_path.rglob("*.bak")) == [prior]


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits")
def test_restore_to_other_volume_keeps_restricted_permissions(tmp_path):
    video = tmp_path / "episode.mkv"
    video.write_bytes(b"edited")
    bak = tmp_path / "episode.bak"
    bak.write_bytes(b"original")
    bak.chmod(0o640)
    replace = os.replace

    def cross_device(src, dest):
        if src == str(bak):
            raise OSError(errno.EXDEV, "different device")
        replace(src, dest)

    with patch("os.replace", side_effect=cross_device):
        restore_backup_file(str(bak), str(video))
    assert video.read_bytes() == b"original"
    assert stat.S_IMODE(video.stat().st_mode) == 0o640
    assert not bak.exists()


def test_hardlink_policy_skip_never_records_a_removal(client):
    from routes import remux as route

    with (
        patch.object(route, "_arr_pause"),
        patch.object(route, "_update_job") as state,
        patch.object(route, "record_action") as action,
        patch.object(route, "remove_subtitle_stream", return_value=None),
    ):
        route._run_remux("job", "/media/file.mkv", 3, 1)
    assert state.call_args.args == ("job", "failed")
    assert "hardlink" in state.call_args.kwargs["error"].lower()
    action.assert_not_called()


@pytest.mark.parametrize("action", ["set-default", "remove-from-container"])
def test_track_edits_reject_import_after_probe(client, tmp_path, action):
    from routes import remux as route

    video = tmp_path / "episode.mkv"
    video.write_bytes(b"old")

    def read(path, use_cache):
        assert use_cache is False
        _replace_video(video)
        return _STREAMS

    with (
        patch.object(route, "_get_video_path", return_value=str(video)),
        patch.object(route, "get_media_streams", side_effect=read),
        patch.object(route, "_executor") as worker,
        patch.object(route, "_arr_pause"),
        patch.object(route, "_update_job") as state,
        patch.object(route, "record_action") as logged,
        patch("subprocess.run") as run,
    ):
        result = client.post(f"/api/v1/library/episodes/10/tracks/3/{action}", json={})
        if action == "set-default":
            assert result.status_code == 409
        else:
            assert result.status_code == 202
            fn, *args = worker.submit.call_args.args
            fn(*args, **worker.submit.call_args.kwargs)
            assert state.call_args.args[1] == "failed"
    logged.assert_not_called()
    run.assert_not_called()
    assert video.read_bytes() == b"new"
