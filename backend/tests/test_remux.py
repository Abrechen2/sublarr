"""Tests for the remux engine and backup cleanup."""

from __future__ import annotations

import os
import tempfile
import time
from unittest.mock import MagicMock, call, patch

import pytest

from remux import (
    RemuxError,
    _detect_backend,
    _remux_mkvmerge,
    _verify,
    remove_subtitle_stream,
    remove_subtitle_streams,
)
from remux.backup_cleanup import cleanup_old_backups, list_backups

# ---------------------------------------------------------------------------
# _detect_backend
# ---------------------------------------------------------------------------


def test_detect_backend_mkv():
    assert _detect_backend("/movies/film.mkv") == "mkvmerge"


def test_detect_backend_mk3d():
    assert _detect_backend("/movies/film.mk3d") == "mkvmerge"


def test_detect_backend_mp4():
    assert _detect_backend("/movies/film.mp4") == "ffmpeg"


def test_detect_backend_avi():
    assert _detect_backend("/movies/film.avi") == "ffmpeg"


# ---------------------------------------------------------------------------
# _verify — duration / stream count / size checks
# ---------------------------------------------------------------------------


def _make_probe(duration, video=1, audio=1, subtitle=1):
    return {
        "format": {"duration": str(duration)},
        "streams": (
            [{"codec_type": "video"}] * video
            + [{"codec_type": "audio"}] * audio
            + [{"codec_type": "subtitle"}] * subtitle
        ),
    }


def test_verify_passes_clean_remux(tmp_path):
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    # Create dummy files so os.path.getsize works
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 900)

    with patch(
        "remux._probe",
        side_effect=[
            _make_probe(3600, subtitle=2),
            _make_probe(3600, subtitle=1),
        ],
    ):
        _verify(orig, new)  # should not raise


def test_verify_passes_multi_stream_removal(tmp_path):
    """_verify with n_removed=2 should pass when 2 subtitle streams are gone."""
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 900)

    with patch(
        "remux._probe",
        side_effect=[
            _make_probe(3600, subtitle=3),
            _make_probe(3600, subtitle=1),
        ],
    ):
        _verify(orig, new, n_removed=2)  # should not raise


def test_verify_passes_phantom_trailing_segment(tmp_path):
    """Container duration inflated by a trailing sub track must not false-positive.

    Regression for Solo Leveling S01E12: the source container reports 1478 s but
    the video stream is only ~1420 s (a removed subtitle track extended the
    segment). After a subtitle-only remux the container shrinks to ~1420 s.
    _verify must compare the video-stream DURATION tags (≈equal) and pass instead
    of comparing the inflated container durations (1478 vs 1420 → false reject).
    """
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 950)

    orig_info = {
        "format": {"duration": "1478.15"},
        "streams": [
            {"codec_type": "video", "tags": {"DURATION": "00:23:40.004000000"}},
            {"codec_type": "audio", "tags": {"DURATION": "00:23:40.063000000"}},
            {"codec_type": "subtitle"},
            {"codec_type": "subtitle"},
        ],
    }
    new_info = {
        "format": {"duration": "1420.5"},
        "streams": [
            {"codec_type": "video", "tags": {"DURATION": "00:23:40.004000000"}},
            {"codec_type": "audio", "tags": {"DURATION": "00:23:40.063000000"}},
            {"codec_type": "subtitle"},
        ],
    }
    with patch("remux._probe", side_effect=[orig_info, new_info]):
        _verify(orig, new, n_removed=1)  # must not raise


def test_verify_fails_truncated_video(tmp_path):
    """A genuinely truncated video (shorter video-stream DURATION) still fails."""
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 950)

    orig_info = {
        "format": {"duration": "1420.0"},
        "streams": [
            {"codec_type": "video", "tags": {"DURATION": "00:23:40.000000000"}},
            {"codec_type": "audio", "tags": {"DURATION": "00:23:40.000000000"}},
            {"codec_type": "subtitle"},
            {"codec_type": "subtitle"},
        ],
    }
    new_info = {
        "format": {"duration": "1360.0"},
        "streams": [
            {"codec_type": "video", "tags": {"DURATION": "00:22:40.000000000"}},  # 60s short
            {"codec_type": "audio", "tags": {"DURATION": "00:23:40.000000000"}},
            {"codec_type": "subtitle"},
        ],
    }
    with (
        patch("remux._probe", side_effect=[orig_info, new_info]),
        pytest.raises(RemuxError, match="Duration mismatch"),
    ):
        _verify(orig, new, n_removed=1)


def test_verify_fails_duration_mismatch(tmp_path):
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 900)

    with (
        patch(
            "remux._probe",
            side_effect=[
                _make_probe(3600, subtitle=2),
                _make_probe(3650, subtitle=1),  # 50s diff > max(5, 3600*0.01=36)
            ],
        ),
        pytest.raises(RemuxError, match="Duration mismatch"),
    ):
        _verify(orig, new)


def test_verify_fails_video_stream_lost(tmp_path):
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 900)

    with (
        patch(
            "remux._probe",
            side_effect=[
                _make_probe(3600, video=1, subtitle=2),
                _make_probe(3600, video=0, subtitle=1),  # lost video
            ],
        ),
        pytest.raises(RemuxError, match="Video stream count"),
    ):
        _verify(orig, new)


def test_verify_fails_file_too_small(tmp_path):
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 100)  # only 10% of original

    with (
        patch(
            "remux._probe",
            side_effect=[
                _make_probe(3600, subtitle=2),
                _make_probe(3600, subtitle=1),
            ],
        ),
        pytest.raises(RemuxError, match="suspiciously small"),
    ):
        _verify(orig, new)


def test_verify_fails_wrong_subtitle_count(tmp_path):
    orig = str(tmp_path / "orig.mkv")
    new = str(tmp_path / "new.mkv")
    with open(orig, "wb") as f:
        f.write(b"x" * 1000)
    with open(new, "wb") as f:
        f.write(b"x" * 900)

    with (
        patch(
            "remux._probe",
            side_effect=[
                _make_probe(3600, subtitle=2),
                _make_probe(3600, subtitle=2),  # subtitle count unchanged → wrong
            ],
        ),
        pytest.raises(RemuxError, match="subtitle stream count"),
    ):
        _verify(orig, new)


# ---------------------------------------------------------------------------
# remove_subtitle_stream — integration (all subprocesses mocked)
# ---------------------------------------------------------------------------


def test_remove_subtitle_stream_mkv_success(tmp_path):
    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)

    with (
        patch("remux._remux_mkvmerge") as mock_remux,
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=True),
        patch("os.replace"),
    ):
        bak = remove_subtitle_stream(video, stream_index=2, subtitle_track_index=0)

    assert bak == video + ".bak"
    mock_remux.assert_called_once()
    # stream_index=2 must be passed as a list to _remux_mkvmerge
    assert mock_remux.call_args[0][1] == [2]


def test_remove_subtitle_stream_ffmpeg_success(tmp_path):
    video = str(tmp_path / "movie.mp4")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)

    with (
        patch("remux._remux_ffmpeg") as mock_remux,
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
        patch("remux._detect_backend", return_value="ffmpeg"),
        patch("os.replace"),
    ):
        bak = remove_subtitle_stream(video, stream_index=3, subtitle_track_index=1)

    assert bak == video + ".bak"
    mock_remux.assert_called_once()
    assert mock_remux.call_args[0][1] == [3]


def test_remove_subtitle_streams_multi_mkv(tmp_path):
    """remove_subtitle_streams removes multiple streams in one mkvmerge call."""
    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)

    with (
        patch("remux._remux_mkvmerge") as mock_remux,
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=True),
        patch("os.replace"),
    ):
        bak = remove_subtitle_streams(video, streams=[(2, 0), (4, 1)])

    assert bak == video + ".bak"
    mock_remux.assert_called_once()
    # Both global indices must be passed as a list
    assert mock_remux.call_args[0][1] == [2, 4]


def test_remove_subtitle_stream_cleans_temp_on_error(tmp_path):
    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)

    with (
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._remux_mkvmerge", side_effect=RemuxError("mkvmerge crashed")),
        pytest.raises(RemuxError),
    ):
        remove_subtitle_stream(video, stream_index=2, subtitle_track_index=0)

    # temp file must be cleaned up
    tmp_files = [f for f in os.listdir(tmp_path) if f != "show.mkv"]
    assert len(tmp_files) == 0


# ---------------------------------------------------------------------------
# _remux_mkvmerge — command construction (regression for exit-2 bug)
# ---------------------------------------------------------------------------


def _fake_completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    result = MagicMock()
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


def test_remux_mkvmerge_builds_single_bang_exclusion_list():
    """mkvmerge --subtitle-tracks needs a single `!` at the start of the list.

    Regression: `!3,!4` is rejected by mkvmerge v91+ because the second `!4`
    is parsed as a BCP 47 language tag. Correct form is `!3,4`.
    """
    with patch("remux.subprocess.run", return_value=_fake_completed(0)) as mock_run:
        _remux_mkvmerge("/videos/show.mkv", [3, 4], "/tmp/out.mkv")

    cmd = mock_run.call_args[0][0]
    assert cmd[0] == "mkvmerge"
    # Positional args of --subtitle-tracks must be the single-bang form
    idx = cmd.index("--subtitle-tracks")
    assert cmd[idx + 1] == "!3,4"


def test_remux_mkvmerge_single_stream_still_uses_bang_prefix():
    with patch("remux.subprocess.run", return_value=_fake_completed(0)) as mock_run:
        _remux_mkvmerge("/videos/show.mkv", [2], "/tmp/out.mkv")

    cmd = mock_run.call_args[0][0]
    idx = cmd.index("--subtitle-tracks")
    assert cmd[idx + 1] == "!2"


def test_remux_mkvmerge_captures_stdout_when_stderr_empty():
    """mkvmerge writes hard errors to stdout, not stderr — both must be logged."""
    with (
        patch(
            "remux.subprocess.run",
            return_value=_fake_completed(
                returncode=2,
                stdout="Error: '!4' is not a valid IETF BCP 47/RFC 5646 language tag",
                stderr="",
            ),
        ),
        pytest.raises(RemuxError, match="BCP 47"),
    ):
        _remux_mkvmerge("/videos/show.mkv", [3, 4], "/tmp/out.mkv")


def test_remux_mkvmerge_prefers_stderr_when_present():
    with (
        patch(
            "remux.subprocess.run",
            return_value=_fake_completed(returncode=2, stdout="ignored", stderr="real error"),
        ),
        pytest.raises(RemuxError, match="real error"),
    ):
        _remux_mkvmerge("/videos/show.mkv", [3], "/tmp/out.mkv")


def test_remux_mkvmerge_exit_1_is_ok():
    """mkvmerge exit code 1 means warnings only — must not raise."""
    with patch("remux.subprocess.run", return_value=_fake_completed(1, stderr="warning")):
        _remux_mkvmerge("/videos/show.mkv", [3], "/tmp/out.mkv")  # no exception


def test_remove_subtitle_stream_fallback_to_ffmpeg_when_mkvmerge_missing(tmp_path):
    """When mkvmerge is not found, the engine falls back to ffmpeg for MKV files."""
    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)

    with (
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=False),
        patch("remux._remux_ffmpeg") as mock_ffmpeg,
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
        patch("os.replace"),
    ):
        bak = remove_subtitle_stream(video, stream_index=2, subtitle_track_index=0)

    assert bak == video + ".bak"
    mock_ffmpeg.assert_called_once()
    assert mock_ffmpeg.call_args[0][1] == [2]


def test_remove_subtitle_stream_ffmpeg_not_found_raises(tmp_path):
    """When both mkvmerge and ffmpeg are missing, raise RemuxError."""
    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 1000)

    with (
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=False),
        patch("remux._remux_ffmpeg", side_effect=RemuxError("ffmpeg not found")),
        pytest.raises(RemuxError, match="ffmpeg not found"),
    ):
        remove_subtitle_stream(video, stream_index=0, subtitle_track_index=0)


# ---------------------------------------------------------------------------
# backup_cleanup
# ---------------------------------------------------------------------------


def test_list_backups_finds_bak_files(tmp_path):
    (tmp_path / "show.mkv.bak").write_bytes(b"x" * 100)
    (tmp_path / "other.txt").write_bytes(b"y")

    result = list_backups([str(tmp_path)])
    assert len(result) == 1
    assert result[0]["path"].endswith(".bak")
    assert result[0]["size_bytes"] == 100


def test_cleanup_deletes_old_backups(tmp_path):
    bak = tmp_path / "old.mkv.bak"
    bak.write_bytes(b"x" * 100)
    # Set mtime to 10 days ago
    old_time = time.time() - 10 * 86400
    os.utime(str(bak), (old_time, old_time))

    result = cleanup_old_backups([str(tmp_path)], retention_days=7)
    assert len(result["deleted"]) == 1
    assert not bak.exists()


def test_cleanup_keeps_recent_backups(tmp_path):
    bak = tmp_path / "recent.mkv.bak"
    bak.write_bytes(b"x" * 100)
    # mtime = now (very recent)

    result = cleanup_old_backups([str(tmp_path)], retention_days=7)
    assert len(result["deleted"]) == 0
    assert bak.exists()


def test_cleanup_zero_retention_skips_all(tmp_path):
    bak = tmp_path / "old.mkv.bak"
    bak.write_bytes(b"x")
    old_time = time.time() - 30 * 86400
    os.utime(str(bak), (old_time, old_time))

    result = cleanup_old_backups([str(tmp_path)], retention_days=0)
    assert result["deleted"] == []
    assert bak.exists()


def test_cleanup_handles_missing_dir():
    result = cleanup_old_backups(["/nonexistent/path/xyz"], retention_days=7)
    assert result["deleted"] == []
    assert result["errors"] == []


# ---------------------------------------------------------------------------
# backup age is the backup's own age, not the source file's
#
# ``_make_backup`` copies with ``shutil.copy2``, which preserves the source
# mtime. Remuxing a file that has sat in the library for months therefore
# produces a brand-new .bak whose mtime is months old — and the retention
# sweep deleted it on its next nightly run, hours after it was created.
# The creation time is already encoded in the filename (``.<epoch>.bak``).
# ---------------------------------------------------------------------------


def test_cleanup_keeps_backup_created_recently_despite_old_mtime(tmp_path):
    created = int(time.time())
    bak = tmp_path / f"show.mkv.{created}.bak"
    bak.write_bytes(b"x" * 100)
    ancient = time.time() - 400 * 86400
    os.utime(str(bak), (ancient, ancient))

    result = cleanup_old_backups([str(tmp_path)], retention_days=7)

    assert result["deleted"] == []
    assert bak.exists()


def test_cleanup_deletes_backup_created_long_ago_despite_fresh_mtime(tmp_path):
    created = int(time.time() - 10 * 86400)
    bak = tmp_path / f"show.mkv.{created}.bak"
    bak.write_bytes(b"x" * 100)
    # mtime is now — irrelevant, the filename carries the creation time

    result = cleanup_old_backups([str(tmp_path)], retention_days=7)

    assert len(result["deleted"]) == 1
    assert not bak.exists()


def test_cleanup_falls_back_to_mtime_for_future_timestamp(tmp_path):
    """A nonsensical (future) stamp must not pin a backup forever."""
    future = int(time.time() + 365 * 86400)
    bak = tmp_path / f"show.mkv.{future}.bak"
    bak.write_bytes(b"x" * 100)
    ancient = time.time() - 400 * 86400
    os.utime(str(bak), (ancient, ancient))

    result = cleanup_old_backups([str(tmp_path)], retention_days=7)

    assert len(result["deleted"]) == 1
    assert not bak.exists()


def test_list_backups_expiry_uses_creation_time_not_mtime(tmp_path):
    from datetime import UTC, datetime

    created = int(time.time())
    bak = tmp_path / f"show.mkv.{created}.bak"
    bak.write_bytes(b"x" * 100)
    ancient = time.time() - 400 * 86400
    os.utime(str(bak), (ancient, ancient))

    entry = list_backups([str(tmp_path)], retention_days=7)[0]

    assert datetime.fromisoformat(entry["expires_at"]) > datetime.now(UTC)


# ---------------------------------------------------------------------------
# _make_backup — trash directory layout
# ---------------------------------------------------------------------------


def test_make_backup_creates_trash_dir(tmp_path):
    from remux import _make_backup

    video = str(tmp_path / "show.mkv")
    trash_root = str(tmp_path / ".sublarr")
    with open(video, "wb") as f:
        f.write(b"x" * 500)

    bak_path = _make_backup(video, use_reflink=False, trash_dir=trash_root)

    assert os.path.exists(bak_path)
    assert ".sublarr" in bak_path or "trash" in bak_path
    assert bak_path.endswith(".bak")


def test_make_backup_raises_when_trash_dir_unavailable(tmp_path):
    """Audit G7: trash-dir creation failure must raise RemuxError instead of
    silently writing a sibling ``.bak`` next to the original.

    The old fallback hid configuration problems (read-only trash mount,
    permission misconfig) and produced "stray .bak files" support
    questions. Failing loud is the right surface so the caller aborts
    the destructive swap.
    """
    from remux import _make_backup

    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 100)

    with (
        patch("os.makedirs", side_effect=OSError("Permission denied")),
        pytest.raises(RemuxError, match="could not create backup"),
    ):
        _make_backup(video, use_reflink=False, trash_dir=".sublarr")

    # The sibling .bak that the legacy fallback would have produced
    # must NOT exist now.
    assert not os.path.exists(video + ".bak")


# ---------------------------------------------------------------------------
# _inherit_file_mode — permissions must survive the temp-file swap
# ---------------------------------------------------------------------------


def _fake_remux_writing(out_bytes: bytes = b"y" * 1500):
    """Return a ``_remux_mkvmerge`` stand-in that actually produces output."""

    def _run(_src, _indices, out_path):
        with open(out_path, "wb") as fh:
            fh.write(out_bytes)

    return _run


# POSIX permission bits do not exist on Windows: os.chmod only toggles the
# read-only flag and os.stat reports 0o666 for any writable file, so these
# mode assertions can only hold on POSIX. Linux CI remains the authority.
_POSIX_MODES_ONLY = pytest.mark.skipif(
    os.name == "nt", reason="POSIX file modes are not representable on Windows"
)


@_POSIX_MODES_ONLY
def test_remove_subtitle_streams_preserves_file_mode(tmp_path):
    """A remux must not leave the video 0600.

    ``tempfile.mkstemp`` creates its file 0600 regardless of umask. Swapping
    that in unchanged made every remuxed episode unreadable for the media
    server, which runs as a different user — Emby aborted playback with
    "Permission denied" while the library entry still looked healthy.
    """
    import stat as _stat

    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)
    os.chmod(video, 0o644)

    with (
        patch("remux._remux_mkvmerge", side_effect=_fake_remux_writing()),
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=True),
    ):
        remove_subtitle_streams(video, streams=[(2, 0)])

    mode = _stat.S_IMODE(os.stat(video).st_mode)
    assert mode == 0o644, f"expected 0644, got {oct(mode)}"
    assert mode & _stat.S_IROTH, "media server (different uid) could not read the file"


@_POSIX_MODES_ONLY
def test_remove_subtitle_streams_by_index_preserves_file_mode(tmp_path):
    """Same guarantee for the by-index twin — it has its own swap site."""
    import stat as _stat

    from remux import remove_subtitle_streams_by_index

    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)
    os.chmod(video, 0o644)

    probe = {
        "streams": [
            {"index": 0, "codec_type": "video"},
            {"index": 1, "codec_type": "audio"},
            {"index": 2, "codec_type": "subtitle"},
            {"index": 3, "codec_type": "subtitle"},
        ]
    }

    with (
        patch("remux.get_media_streams", return_value=probe),
        patch("remux._which", return_value=True),
        patch("remux.check_hardlink_policy", return_value=True),
        patch("remux._remux_mkvmerge", side_effect=_fake_remux_writing()),
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
    ):
        remove_subtitle_streams_by_index(video, drop_indices=[1])

    mode = _stat.S_IMODE(os.stat(video).st_mode)
    assert mode == 0o644, f"expected 0644, got {oct(mode)}"


@_POSIX_MODES_ONLY
def test_inherit_file_mode_copies_unusual_modes(tmp_path):
    """The original's bits are copied verbatim, not forced to a fixed 0644."""
    import stat as _stat

    from remux import _inherit_file_mode

    src = tmp_path / "orig.mkv"
    dst = tmp_path / "new.mkv"
    src.write_bytes(b"a")
    dst.write_bytes(b"b")
    os.chmod(src, 0o640)
    os.chmod(dst, 0o600)

    _inherit_file_mode(str(src), str(dst))

    assert _stat.S_IMODE(os.stat(dst).st_mode) == 0o640


def test_inherit_file_mode_falls_back_when_source_gone(tmp_path):
    """A vanished original must not leave the replacement at 0600."""
    import stat as _stat

    from remux import _inherit_file_mode

    dst = tmp_path / "new.mkv"
    dst.write_bytes(b"b")
    os.chmod(dst, 0o600)

    _inherit_file_mode(str(tmp_path / "does-not-exist.mkv"), str(dst))

    mode = _stat.S_IMODE(os.stat(dst).st_mode)
    assert mode & _stat.S_IROTH, f"fallback left it unreadable: {oct(mode)}"


# ---------------------------------------------------------------------------
# Orphaned temp files — a killed remux must not leave gigabytes behind forever
# ---------------------------------------------------------------------------


def test_remux_temp_is_hidden_and_namespaced(tmp_path):
    """The work file lands in the user's library, so it must not look like media.

    A bare ``tmpXXXX.mkv`` shows up in the library and in a media-server scan,
    and cannot be told apart from anything else — which is what made the
    leftovers unsafe to collect automatically.
    """
    from remux import _TMP_PREFIX, _new_remux_temp

    fd, tmp = _new_remux_temp(str(tmp_path), ".mkv")
    os.close(fd)

    name = os.path.basename(tmp)
    assert name.startswith(_TMP_PREFIX), name
    assert name.startswith("."), "temp must be hidden from library scans"
    assert name.endswith(".mkv")


def test_sweep_removes_stale_temp(tmp_path):
    from remux import _TMP_PREFIX, _sweep_orphaned_temps

    stale = tmp_path / f"{_TMP_PREFIX}abc.mkv"
    stale.write_bytes(b"x" * 100)
    old = time.time() - (7 * 60 * 60)
    os.utime(stale, (old, old))

    assert _sweep_orphaned_temps(str(tmp_path)) == 1
    assert not stale.exists()


def test_sweep_spares_a_running_remux(tmp_path):
    """A concurrent worker's temp is young — sweeping it would corrupt its run."""
    from remux import _TMP_PREFIX, _sweep_orphaned_temps

    fresh = tmp_path / f"{_TMP_PREFIX}xyz.mkv"
    fresh.write_bytes(b"x" * 100)

    assert _sweep_orphaned_temps(str(tmp_path)) == 0
    assert fresh.exists()


def test_sweep_never_touches_media(tmp_path):
    """Only our own prefix is eligible — never the user's files."""
    from remux import _sweep_orphaned_temps

    episode = tmp_path / "Show - S01E01.mkv"
    legacy = tmp_path / "tmpdeadbeef.mkv"  # pre-fix orphan, deliberately not ours
    for f in (episode, legacy):
        f.write_bytes(b"x" * 100)
        old = time.time() - (99 * 60 * 60)
        os.utime(f, (old, old))

    assert _sweep_orphaned_temps(str(tmp_path)) == 0
    assert episode.exists()
    assert legacy.exists()


def test_sweep_survives_undeletable_temp(tmp_path):
    """A temp we cannot remove must not abort the remux the user asked for."""
    from remux import _TMP_PREFIX, _sweep_orphaned_temps

    stale = tmp_path / f"{_TMP_PREFIX}locked.mkv"
    stale.write_bytes(b"x" * 100)
    old = time.time() - (7 * 60 * 60)
    os.utime(stale, (old, old))

    with patch("os.unlink", side_effect=OSError("device busy")):
        assert _sweep_orphaned_temps(str(tmp_path)) == 0
    assert stale.exists()


def test_sweep_tolerates_missing_directory():
    from remux import _sweep_orphaned_temps

    assert _sweep_orphaned_temps("/nonexistent/path/for/sure") == 0


def test_remove_subtitle_streams_sweeps_before_remuxing(tmp_path):
    """The sweep is wired into the real entry point, not just available."""
    from remux import _TMP_PREFIX

    video = str(tmp_path / "show.mkv")
    with open(video, "wb") as f:
        f.write(b"x" * 2000)

    stale = tmp_path / f"{_TMP_PREFIX}leftover.mkv"
    stale.write_bytes(b"y" * 500)
    old = time.time() - (8 * 60 * 60)
    os.utime(stale, (old, old))

    with (
        patch("remux._remux_mkvmerge", side_effect=_fake_remux_writing()),
        patch("remux._verify"),
        patch("remux._make_backup", return_value=video + ".bak"),
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=True),
    ):
        remove_subtitle_streams(video, streams=[(2, 0)])

    assert not stale.exists(), "orphan survived a remux in its own directory"


def _container_only(duration, subtitles):
    """A WEB-DL muxed without per-stream durations: only the container length is known."""
    return {
        "format": {"duration": str(duration)},
        "streams": [
            {"codec_type": "video"},
            {"codec_type": "audio"},
            *[{"codec_type": "subtitle"} for _ in range(subtitles)],
        ],
    }


def test_a_container_only_file_may_lose_a_phantom_tail(tmp_path):
    """Real file 2026-12-05: container 1524 s, video 1440 s, removing 3 subtitle tracks."""
    orig, new = str(tmp_path / "o.mkv"), str(tmp_path / "n.mkv")
    open(orig, "wb").write(b"x" * 1000)
    open(new, "wb").write(b"x" * 990)
    with patch("remux._probe", side_effect=[_container_only(1524, 4), _container_only(1440, 1)]):
        _verify(orig, new, n_removed=3)  # must not raise


def test_a_container_only_file_that_lost_a_tenth_of_its_size_still_fails(tmp_path):
    orig, new = str(tmp_path / "o.mkv"), str(tmp_path / "n.mkv")
    open(orig, "wb").write(b"x" * 1000)
    open(new, "wb").write(b"x" * 800)
    with (
        patch("remux._probe", side_effect=[_container_only(1524, 4), _container_only(1440, 1)]),
        pytest.raises(RemuxError, match="suspiciously small"),
    ):
        _verify(orig, new, n_removed=3)


def test_a_container_only_file_that_lost_a_fifth_of_its_length_still_fails(tmp_path):
    orig, new = str(tmp_path / "o.mkv"), str(tmp_path / "n.mkv")
    open(orig, "wb").write(b"x" * 1000)
    open(new, "wb").write(b"x" * 990)
    with (
        patch("remux._probe", side_effect=[_container_only(1524, 4), _container_only(1100, 1)]),
        pytest.raises(RemuxError, match="Duration mismatch"),
    ):
        _verify(orig, new, n_removed=3)
