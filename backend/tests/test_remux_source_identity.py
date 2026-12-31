"""Destructive remux plans must still describe the file at the time of the swap."""

import errno
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest

import remux
from remux.backup_cleanup import record_replacement, restore_backup_file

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
    ):
        bak = remux.remove_subtitle_streams_by_index(str(video), [1], trash_dir=str(tmp_path))
    assert Path(bak).read_bytes() == b"old"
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
    record_replacement(str(bak), str(video))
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


def test_same_size_edit_during_probe_with_mtime_restored(tmp_path):
    video = tmp_path / "episode.mkv"
    video.write_bytes(b"old")
    original = remux.file_identity(str(video))
    st = video.stat()
    video.write_bytes(b"new")
    os.utime(video, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(remux.RemuxError, match="changed"):
        remux._assert_unchanged(str(video), original)


def test_remux_backup_cannot_restore_over_a_later_import(tmp_path):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    with (
        patch("remux._detect_backend", return_value="ffmpeg"),
        patch("remux._remux_ffmpeg"),
        patch("remux._verify"),
    ):
        bak = remux.remove_subtitle_streams(str(video), [(3, 1)], trash_dir=str(tmp_path))
    _replace_video(video)
    with pytest.raises(OSError):
        restore_backup_file(bak, str(video))
    assert video.read_bytes() == b"new"
    assert Path(bak).read_bytes() == b"old"


def _remux_in_trash(video):
    with (
        patch("remux._detect_backend", return_value="ffmpeg"),
        patch("remux._remux_ffmpeg"),
        patch("remux._verify"),
    ):
        return remux.remove_subtitle_streams(
            str(video), [(3, 1)], use_reflink=False, trash_dir=str(video.parent)
        )


@pytest.mark.parametrize("change", ["removed", "replaced"])
def test_copied_backup_lost_before_swap_preserves_original(tmp_path, change):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    inherit = remux._inherit_file_mode

    def change_backup(src, tmp):
        inherit(src, tmp)
        (backup,) = tmp_path.rglob("*.bak")
        assert not backup.samefile(video)
        if change == "removed":
            backup.unlink()
        else:
            _replace_video(backup)

    with (
        patch("remux._link_backup", return_value=None),
        patch("remux._inherit_file_mode", side_effect=change_backup),
        pytest.raises(remux.RemuxError),
    ):
        _remux_in_trash(video)
    assert video.read_bytes() == b"old"
    if change == "replaced":
        (backup,) = tmp_path.rglob("*.bak")
        assert backup.read_bytes() == b"new"


def test_failed_manifest_write_cannot_authorize_restore_over_import(tmp_path):
    from remux.backup_cleanup import read_origin
    from utils.atomic_write import atomic_write_bytes

    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")

    def fail_final_write(path, data, **kwargs):
        if b'"target_revision"' in data:
            raise OSError(errno.ENOSPC, "disk full")
        atomic_write_bytes(path, data, **kwargs)

    with patch("utils.atomic_write.atomic_write_bytes", side_effect=fail_final_write):
        bak = _remux_in_trash(video)
    _replace_video(video)
    with pytest.raises(OSError):
        restore_backup_file(bak, str(video))
    assert video.read_bytes() == b"new"
    assert Path(bak).read_bytes() == b"old"
    assert read_origin(bak) is None


def test_import_immediately_after_swap_is_not_registered_as_the_remux(tmp_path):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    replace = os.replace

    def import_after_swap(src, dst):
        replace(src, dst)
        if dst == str(video):
            imported = tmp_path / "import.mp4"
            imported.write_bytes(b"new")
            replace(imported, video)

    with patch("os.replace", side_effect=import_after_swap):
        bak = _remux_in_trash(video)
    with pytest.raises(OSError):
        restore_backup_file(bak, str(video))
    assert video.read_bytes() == b"new"
    assert Path(bak).read_bytes() == b"old"


def test_restore_refuses_missing_manifest_during_cross_device_copy(tmp_path):
    from remux.backup_cleanup import origin_path_for

    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    bak = _remux_in_trash(video)
    replace = os.replace

    def cross_device(src, dst):
        if src == bak:
            Path(origin_path_for(bak)).unlink()
            imported = tmp_path / "import.mp4"
            imported.write_bytes(b"new")
            replace(imported, video)
            raise OSError(errno.EXDEV, "different device")
        replace(src, dst)

    with patch("os.replace", side_effect=cross_device), pytest.raises(OSError):
        restore_backup_file(bak, str(video))
    assert video.read_bytes() == b"new"
    assert Path(bak).read_bytes() == b"old"


@pytest.mark.parametrize("copied", [False, True])
def test_completed_remux_restores_the_original_pair(tmp_path, copied, monkeypatch):
    from remux.backup_cleanup import origin_path_for, read_origin

    video = tmp_path / "episode.mp4"
    video.write_bytes(b"old")
    if copied:
        monkeypatch.setattr(remux, "_link_backup", lambda *args: None)
    bak = _remux_in_trash(video)
    assert read_origin(bak) == str(video)
    assert video.read_bytes() != b"old"
    restore_backup_file(bak, str(video))
    assert video.read_bytes() == b"old"
    assert not Path(bak).exists()
    assert not Path(origin_path_for(bak)).exists()
