"""Tests for backend/routes/video_sync.py and backend/services/video_sync.py."""

from unittest.mock import MagicMock, patch

import pytest

# ─── Engine endpoint ─────────────────────────────────────────────────────────


def test_get_engines_returns_dict(client):
    """GET /engines returns a JSON object with engine availability."""
    with patch(
        "services.video_sync.get_available_engines",
        return_value={"ffsubsync": False, "alass": False},
    ):
        resp = client.get("/api/v1/tools/video-sync/engines")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "ffsubsync" in data
    assert "alass" in data


# ─── Validation ──────────────────────────────────────────────────────────────


def test_start_sync_missing_file_path(client):
    """POST without file_path returns 400."""
    resp = client.post("/api/v1/tools/video-sync", json={"video_path": "/v.mkv"})
    assert resp.status_code == 400
    assert "file_path" in resp.get_json()["error"]


def test_start_sync_nonexistent_subtitle(client):
    """A missing subtitle outside media_path is refused (403) before the 404.

    Containment is checked first so the 404 never confirms host paths; the
    404 case inside media_path is covered in test_video_sync_path_guards.py.
    """
    resp = client.post(
        "/api/v1/tools/video-sync",
        json={
            "file_path": "/nonexistent.srt",
            "video_path": "/v.mkv",
            "engine": "ffsubsync",
        },
    )
    assert resp.status_code == 403


def test_start_sync_ffsubsync_missing_video_path(client, tmp_path):
    """ffsubsync without video_path returns 400."""
    sub = tmp_path / "ep.de.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    resp = client.post(
        "/api/v1/tools/video-sync",
        json={
            "file_path": str(sub),
            "engine": "ffsubsync",
        },
    )
    assert resp.status_code == 400
    assert "video_path" in resp.get_json()["error"]


def test_start_sync_alass_missing_reference(client, tmp_path):
    """alass without reference_path or reference_track_index returns 400."""
    sub = tmp_path / "ep.de.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    resp = client.post(
        "/api/v1/tools/video-sync",
        json={
            "file_path": str(sub),
            "engine": "alass",
        },
    )
    assert resp.status_code == 400


def test_start_sync_unknown_engine(client, tmp_path):
    """Unknown engine returns 400."""
    sub = tmp_path / "ep.de.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    resp = client.post(
        "/api/v1/tools/video-sync",
        json={
            "file_path": str(sub),
            "engine": "imaginary-engine",
        },
    )
    assert resp.status_code == 400


# ─── Job creation ────────────────────────────────────────────────────────────


def test_start_sync_queues_job(client, tmp_path):
    """Valid request queues a background job and returns 202 with job_id."""
    sub = tmp_path / "ep.de.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    # video_path must be under SUBLARR_MEDIA_PATH (set to temp dir in tests)
    video = tmp_path / "ep.mkv"
    with patch("routes.video_sync._executor") as mock_exec:
        resp = client.post(
            "/api/v1/tools/video-sync",
            json={
                "file_path": str(sub),
                "video_path": str(video),
                "engine": "ffsubsync",
            },
        )
    assert resp.status_code == 202
    data = resp.get_json()
    assert "job_id" in data
    assert len(data["job_id"]) == 36  # UUID format
    mock_exec.submit.assert_called_once()


def test_start_sync_alass_with_reference_path(client, tmp_path):
    """alass with explicit reference_path queues a job."""
    sub = tmp_path / "ep.de.srt"
    ref = tmp_path / "ep.jpn.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    ref.write_text("1\n00:00:01,200 --> 00:00:02,200\nHello ref\n", encoding="utf-8")
    with patch("routes.video_sync._executor") as mock_exec:
        resp = client.post(
            "/api/v1/tools/video-sync",
            json={
                "file_path": str(sub),
                "engine": "alass",
                "reference_path": str(ref),
            },
        )
    assert resp.status_code == 202
    mock_exec.submit.assert_called_once()


# ─── /auto-sync/bulk — scope branches + sidecar coverage ────────────────────


def _bulk_make_video(tmp_path, name: str, langs=("de", "en")):
    """Helper: create a fake video + one or more sidecars next to it. Returns the video path."""
    video = tmp_path / f"{name}.mkv"
    video.write_text("video")
    for lang in langs:
        (tmp_path / f"{name}.{lang}.srt").write_text(f"1\n00:00:01,000 --> 00:00:02,000\n{lang}\n")
    return str(video)


def test_bulk_rejects_unknown_scope(client):
    """scope must be one of the documented values — anything else returns 400."""
    resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "imaginary"})
    assert resp.status_code == 400
    assert "scope" in resp.get_json()["error"]


def test_bulk_rejects_series_without_id(client):
    """scope='series' requires series_id — otherwise the call is ambiguous."""
    resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "series"})
    assert resp.status_code == 400
    assert "series_id" in resp.get_json()["error"]


def test_bulk_queues_one_job_per_sidecar(client, tmp_path):
    """The previous bulk implementation queued only the first sidecar per video.
    Two-language episodes lost half the work. Lock in: every sidecar gets a job.
    """
    video_path = _bulk_make_video(tmp_path, "ep01", langs=("de", "en", "ja"))

    with (
        patch("routes.video_sync._bulk_videos_from_sonarr", return_value=[video_path]),
        patch("routes.video_sync._submit_sync") as mock_submit,
    ):
        resp = client.post(
            "/api/v1/tools/auto-sync/bulk", json={"scope": "library", "engine": "ffsubsync"}
        )

    assert resp.status_code == 202
    data = resp.get_json()
    assert data["queued"] == 3, "expected one job per sidecar (de + en + ja)"
    assert mock_submit.call_count == 3
    # Deduplication guard: same sub never queued twice within one bulk request.
    submitted_subs = {call.args[3] for call in mock_submit.call_args_list}
    assert len(submitted_subs) == 3


def test_bulk_scope_radarr_uses_radarr_helper(client, tmp_path):
    """scope='radarr' MUST source paths from the Radarr helper, not Sonarr."""
    video_path = _bulk_make_video(tmp_path, "movie")

    with (
        patch(
            "routes.video_sync._bulk_videos_from_radarr", return_value=[video_path]
        ) as mock_radarr,
        patch("routes.video_sync._bulk_videos_from_sonarr") as mock_sonarr,
        patch("routes.video_sync._submit_sync"),
    ):
        resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "radarr"})

    assert resp.status_code == 202
    mock_radarr.assert_called_once()
    mock_sonarr.assert_not_called()
    assert resp.get_json()["videos_considered"] == {"radarr": 1}


def test_bulk_scope_standalone_uses_standalone_helper(client, tmp_path):
    """scope='standalone' walks standalone folders, not the *arr APIs."""
    video_path = _bulk_make_video(tmp_path, "standalone_ep")

    with (
        patch(
            "routes.video_sync._bulk_videos_from_standalone", return_value=[video_path]
        ) as mock_sa,
        patch("routes.video_sync._bulk_videos_from_sonarr") as mock_sonarr,
        patch("routes.video_sync._bulk_videos_from_radarr") as mock_radarr,
        patch("routes.video_sync._submit_sync"),
    ):
        resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "standalone"})

    assert resp.status_code == 202
    mock_sa.assert_called_once()
    mock_sonarr.assert_not_called()
    mock_radarr.assert_not_called()
    assert resp.get_json()["videos_considered"] == {"standalone": 1}


def test_bulk_scope_all_unions_all_three_sources(client, tmp_path):
    """scope='all' must hit all three helpers and combine the video lists."""
    v1 = _bulk_make_video(tmp_path, "sonarr_ep")
    v2 = _bulk_make_video(tmp_path, "movie")
    v3 = _bulk_make_video(tmp_path, "standalone_ep")

    with (
        patch("routes.video_sync._bulk_videos_from_sonarr", return_value=[v1]),
        patch("routes.video_sync._bulk_videos_from_radarr", return_value=[v2]),
        patch("routes.video_sync._bulk_videos_from_standalone", return_value=[v3]),
        patch("routes.video_sync._submit_sync") as mock_submit,
    ):
        resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "all"})

    assert resp.status_code == 202
    data = resp.get_json()
    assert data["videos_considered"] == {"sonarr": 1, "radarr": 1, "standalone": 1}
    # 3 videos × 2 sidecars each (de + en defaults from _bulk_make_video).
    assert data["queued"] == 6
    assert mock_submit.call_count == 6


def test_bulk_reports_skip_reasons(client, tmp_path):
    """Skipped videos are tallied by reason so the user can diagnose drop-offs."""
    real_video = _bulk_make_video(tmp_path, "real_ep")
    missing_video = str(tmp_path / "nonexistent.mkv")
    # No sidecars next to this one — should land in 'no_sidecar' bucket.
    bare_video = str(tmp_path / "bare.mkv")
    (tmp_path / "bare.mkv").write_text("x")

    with (
        patch(
            "routes.video_sync._bulk_videos_from_sonarr",
            return_value=[real_video, missing_video, bare_video],
        ),
        patch("routes.video_sync._submit_sync"),
    ):
        resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "library"})

    data = resp.get_json()
    assert data["skipped"]["missing_file"] == 1
    assert data["skipped"]["no_sidecar"] == 1
    assert data["queued"] == 2  # 2 sidecars on the real video


# ─── app_context regression (worker thread DB writes + after_sync hooks) ────


def test_submit_sync_wraps_worker_in_app_context(app_ctx):
    """_submit_sync MUST push the Flask app context inside the worker thread,
    otherwise sync_with_ffsubsync's write_sync_job_run and after_sync triggers
    silently fail with "Working outside of application context"
    (see feedback_flask_app_context_in_threads memory).
    """
    from flask import current_app, has_app_context

    from routes import video_sync as vs

    captured: dict = {"runner": None}

    class _CapturingExecutor:
        def submit(self, fn, *args, **kwargs):
            captured["runner"] = (fn, args, kwargs)

    seen: dict = {"has_ctx": False, "current_app_name": None}

    def _fake_run_sync(*args, **kwargs):
        seen["has_ctx"] = has_app_context()
        seen["current_app_name"] = current_app.name

    with (
        patch.object(vs, "_executor", _CapturingExecutor()),
        patch.object(vs, "_run_sync", _fake_run_sync),
    ):
        vs._submit_sync(app_ctx, "job-1", "ffsubsync", "/sub.srt", "/v.mkv", None, None)
        # Executor was called with our generated wrapper
        fn, _args, _kwargs = captured["runner"]
        # Invoke the wrapper as the worker would — must be inside the patch
        # scope so the fake _run_sync (which captures the context state) runs
        fn()

    assert seen["has_ctx"] is True, "worker ran outside app context — DB writes will fail"
    assert seen["current_app_name"]


def test_start_sync_uses_submit_sync_with_current_app(client, tmp_path):
    """POST /video-sync routes through _submit_sync (not _executor.submit directly)
    so the captured app is the live Flask app, not a None placeholder.
    """
    sub = tmp_path / "ep.de.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    video = tmp_path / "ep.mkv"

    with patch("routes.video_sync._submit_sync") as mock_submit:
        resp = client.post(
            "/api/v1/tools/video-sync",
            json={"file_path": str(sub), "video_path": str(video), "engine": "ffsubsync"},
        )

    assert resp.status_code == 202
    mock_submit.assert_called_once()
    # First positional arg is the app — must be a real Flask app, not None / a string
    submitted_app = mock_submit.call_args[0][0]
    assert submitted_app is not None
    assert hasattr(submitted_app, "app_context")


# ─── Status ──────────────────────────────────────────────────────────────────


def test_sync_status_not_found(client):
    """GET status for unknown job_id returns 404."""
    resp = client.get("/api/v1/tools/video-sync/nonexistent-uuid-1234")
    assert resp.status_code == 404
    assert "error" in resp.get_json()


def test_sync_status_reflects_queued_state(client, tmp_path):
    """Status endpoint returns 'queued' right after job creation."""
    sub = tmp_path / "ep.de.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    video = tmp_path / "ep.mkv"
    with patch("routes.video_sync._executor"):
        resp = client.post(
            "/api/v1/tools/video-sync",
            json={
                "file_path": str(sub),
                "video_path": str(video),
                "engine": "ffsubsync",
            },
        )
    job_id = resp.get_json()["job_id"]

    status_resp = client.get(f"/api/v1/tools/video-sync/{job_id}")
    assert status_resp.status_code == 200
    data = status_resp.get_json()
    assert data["job_id"] == job_id
    assert data["status"] == "queued"


# ─── Service unit tests ───────────────────────────────────────────────────────


def test_sync_unavailable_error_when_ffsubsync_missing(tmp_path):
    """sync_with_ffsubsync raises SyncUnavailableError when not installed."""
    from services.video_sync import SyncUnavailableError, sync_with_ffsubsync

    sub = tmp_path / "ep.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    # Availability is checked dynamically via shutil.which / _check_module
    with (
        patch("services.video_sync.shutil.which", return_value=None),
        patch("services.video_sync._check_module", return_value=False),
    ):
        try:
            sync_with_ffsubsync(str(sub), "/video.mkv")
            assert False, "Expected SyncUnavailableError"
        except SyncUnavailableError:
            pass


def test_sync_unavailable_error_when_alass_missing(tmp_path):
    """sync_with_alass raises SyncUnavailableError when not installed."""
    from services.video_sync import SyncUnavailableError, sync_with_alass

    sub = tmp_path / "ep.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    # Availability is checked dynamically via shutil.which
    with patch("services.video_sync.shutil.which", return_value=None):
        try:
            sync_with_alass(str(sub), "/ref.srt")
            assert False, "Expected SyncUnavailableError"
        except SyncUnavailableError:
            pass


def test_ffsubsync_rejects_shift_above_sanity_threshold(tmp_path):
    """sync_with_ffsubsync raises SyncSanityThresholdError when the engine
    returns a shift larger than sync_sanity_threshold_ms — the destination
    sidecar must be left untouched (bulk callers depend on this; mis-locks
    in the ±56-60s band would otherwise corrupt the library at scale).

    Mirrors the gate already enforced by
    ``services.sync_engines.orchestrator.SyncOrchestrator``.
    """
    from services.video_sync import SyncSanityThresholdError, sync_with_ffsubsync

    sub = tmp_path / "ep.srt"
    original = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"
    sub.write_text(original)

    # ffsubsync "succeeded" but with an insane 55.7s shift (in the ±56-60s
    # mis-lock band) — threshold is 45_000 ms.
    fake_result = MagicMock(returncode=0, stderr="INFO offset seconds: 55.720", stdout="")
    fake_settings = MagicMock(sync_sanity_threshold_ms=45_000)

    try:
        with (
            patch("services.video_sync.shutil.which", return_value="/usr/bin/ffsubsync"),
            patch("services.video_sync.subprocess.run", return_value=fake_result),
            patch("config.get_settings", return_value=fake_settings),
        ):
            sync_with_ffsubsync(str(sub), "/video.mkv")
        raise AssertionError("Expected SyncSanityThresholdError")
    except SyncSanityThresholdError as exc:
        assert "55720" in str(exc) or "55,720" in str(exc)
        assert "45000" in str(exc) or "45,000" in str(exc)

    # Sidecar must not have been overwritten with the bad ffsubsync output.
    assert sub.read_text() == original


def test_ffsubsync_accepts_shift_below_sanity_threshold(tmp_path):
    """sync_with_ffsubsync proceeds normally when shift is under the threshold."""
    from services.video_sync import sync_with_ffsubsync

    sub = tmp_path / "ep.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    fake_result = MagicMock(returncode=0, stderr="INFO offset seconds: 1.234", stdout="")
    fake_settings = MagicMock(sync_sanity_threshold_ms=45_000)

    with (
        patch("services.video_sync.shutil.which", return_value="/usr/bin/ffsubsync"),
        patch("services.video_sync.subprocess.run", return_value=fake_result),
        patch("config.get_settings", return_value=fake_settings),
    ):
        result = sync_with_ffsubsync(str(sub), "/video.mkv")
    assert result["shift_ms"] == 1234
    assert result["engine"] == "ffsubsync"


def test_parse_ffsubsync_shift():
    """_parse_ffsubsync_shift extracts ms from ffsubsync output (legacy + modern)."""
    from services.video_sync import _parse_ffsubsync_shift

    assert _parse_ffsubsync_shift("offset: 1.234 s applied") == 1234
    assert _parse_ffsubsync_shift("no offset info") is None
    assert _parse_ffsubsync_shift("Offset: -0.5 s") == -500
    # ffsubsync ≥0.4 — rich-logger format with trailing source-location annotation
    assert (
        _parse_ffsubsync_shift(
            "[13:51:53] INFO     offset seconds: 22.960                      ffsubsync.py:189"
        )
        == 22960
    )
    assert (
        _parse_ffsubsync_shift(
            "           INFO     offset seconds: -0.990                      ffsubsync.py:189"
        )
        == -990
    )
    assert _parse_ffsubsync_shift("offset seconds: 0.000") == 0


def test_parse_ffsubsync_shift_engine_class():
    """sync_engines.ffsubsync_engine._parse_ffsubsync_shift is the shared parser."""
    from services.sync_engines.ffsubsync_engine import _parse_ffsubsync_shift

    assert _parse_ffsubsync_shift("offset: 1.234 s applied") == 1234
    assert _parse_ffsubsync_shift("no offset info") is None
    assert _parse_ffsubsync_shift("Offset: -0.5 s") == -500
    assert _parse_ffsubsync_shift("estimated shift: 0.42s") == 420
    assert (
        _parse_ffsubsync_shift(
            "[13:51:53] INFO     offset seconds: 22.960                      ffsubsync.py:189"
        )
        == 22960
    )
    assert (
        _parse_ffsubsync_shift(
            "           INFO     offset seconds: -0.990                      ffsubsync.py:189"
        )
        == -990
    )
    assert _parse_ffsubsync_shift("offset seconds: 0.000") == 0


def test_get_available_engines_returns_bools():
    """get_available_engines returns bool values for each engine."""
    from services.video_sync import get_available_engines

    engines = get_available_engines()
    assert isinstance(engines["ffsubsync"], bool)
    assert isinstance(engines["alass"], bool)


def test_make_backup_writes_into_hidden_sublarr_backups(tmp_path):
    """Sync backups must land in .sublarr/backups/, never beside the active sub.

    Regression: a sibling ``<base>.bak.<ext>`` in the media root gets picked
    up by Plex/Emby/Jellyfin as a Bashkir (.bak) subtitle track and is not
    swept by retention. The backup belongs in the hidden backups dir.
    """
    from services.video_sync import _make_backup

    sub = tmp_path / "Show - S01E01.en.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nhi\n", encoding="utf-8")

    backup = _make_backup(str(sub))

    expected = tmp_path / ".sublarr" / "backups" / "Show - S01E01.en.bak.srt"
    assert backup == str(expected)
    assert expected.is_file()
    # No sibling .bak left in the (visible) media root.
    assert not (tmp_path / "Show - S01E01.en.bak.srt").exists()
    assert list(tmp_path.glob("*.bak.*")) == []


_FFSUBSYNC_SCALED_OUTPUT = (
    "INFO     offset seconds: 35.500\nINFO     framerate scale factor: 1.042\n"
)


def test_parse_ffsubsync_scale():
    from services.video_sync import _parse_ffsubsync_scale

    assert _parse_ffsubsync_scale(_FFSUBSYNC_SCALED_OUTPUT) == 1.042
    assert _parse_ffsubsync_scale("INFO framerate scale factor: 1.000") == 1.0
    assert _parse_ffsubsync_scale("no scale info") == 1.0


def test_ffsubsync_rejects_framerate_scaling(tmp_path):
    """A result that stretches the timeline is refused; the sidecar stays untouched.

    Prod 2026-10-03: every scaled result in 24 h was wrong — ffsubsync picked a
    25/24 ratio on files whose subtitle already matched the video's length, so
    the error grew to ~60 s by the end of the episode. The shift alone (35.5 s
    here) sits under the 60 s gate.
    """
    from services.video_sync import SyncSanityThresholdError, sync_with_ffsubsync

    sub = tmp_path / "ep.srt"
    original = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"
    sub.write_text(original)

    fake_result = MagicMock(returncode=0, stderr=_FFSUBSYNC_SCALED_OUTPUT, stdout="")
    fake_settings = MagicMock(sync_sanity_threshold_ms=60_000)

    with (
        patch("services.video_sync.shutil.which", return_value="/usr/bin/ffsubsync"),
        patch("services.video_sync.subprocess.run", return_value=fake_result),
        patch("config.get_settings", return_value=fake_settings),
        patch("services.segment_sync.load_speech", return_value=None),
        pytest.raises(SyncSanityThresholdError, match="framerate scale factor 1.042"),
    ):
        sync_with_ffsubsync(str(sub), "/video.mkv")

    assert sub.read_text() == original


_LONG_SIGN_ASS = """[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sign,Arial,40,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,8,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:10.00,0:00:25.00,Sign,,0,0,0,,{\\\\pos(960,100)}A sign shown for fifteen seconds
Dialogue: 0,0:00:30.00,0:00:32.00,Sign,,0,0,0,,Short line
"""


def test_ffsubsync_shift_is_applied_to_the_original_not_its_capped_output(tmp_path):
    """ffsubsync caps every event at 10 s in the file it writes (prod 2026-10-07:
    120 signs of one episode ended exactly 10 s after they started). Only its
    measured shift is used; the 15 s sign keeps its 15 s."""
    import pysubs2

    from services.video_sync import sync_with_ffsubsync

    sub = tmp_path / "ep.en.ass"
    sub.write_text(_LONG_SIGN_ASS, encoding="utf-8")

    def fake_run(cmd, **kwargs):
        out = cmd[cmd.index("-o") + 1]
        capped = _LONG_SIGN_ASS.replace("0:00:25.00", "0:00:20.00")
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(capped.replace("0:00:10.00", "0:00:11.50"))
        return MagicMock(
            returncode=0,
            stderr="INFO offset seconds: 1.500\nframerate scale factor: 1.000",
            stdout="",
        )

    with (
        patch("services.video_sync.shutil.which", return_value="/usr/bin/ffsubsync"),
        patch("services.video_sync.subprocess.run", side_effect=fake_run),
        patch("config.get_settings", return_value=MagicMock(sync_sanity_threshold_ms=60_000)),
    ):
        sync_with_ffsubsync(str(sub), "/video.mkv")

    events = pysubs2.load(str(sub)).events
    assert (events[0].start, events[0].end) == (11_500, 26_500)
    assert (events[1].start, events[1].end) == (31_500, 33_500)
    assert "\\pos(960,100)" in events[0].text


def test_an_unreadable_original_keeps_ffsubsyncs_output(tmp_path):
    from services.video_sync import shift_original_into

    original = tmp_path / "ep.srt"
    original.write_bytes(b"\xff\xfe\x00garbage")
    out = tmp_path / "out.srt"
    out.write_text("ffsubsync output")

    assert shift_original_into(str(original), str(out), 1500) is False
    assert out.read_text() == "ffsubsync output"


# ─── /auto-sync/bulk in standalone mode (no Sonarr) ─────────────────────────


def _bulk_standalone_library(client, tmp_path):
    """Two standalone series folders and one standalone movie, one sidecar each."""
    from datetime import UTC, datetime

    from db.models.standalone import StandaloneMovie, StandaloneSeries
    from extensions import db

    show_a = tmp_path / "show_a"
    show_b = tmp_path / "show_b"
    movies = tmp_path / "movies"
    for d in (show_a, show_b, movies):
        d.mkdir()
    _bulk_make_video(show_a, "a01", langs=("de",))
    _bulk_make_video(show_b, "b01", langs=("de",))
    movie = _bulk_make_video(movies, "film", langs=("de",))
    now = datetime.now(UTC)
    with client.application.app_context():
        a = StandaloneSeries(title="A", folder_path=str(show_a), created_at=now, updated_at=now)
        b = StandaloneSeries(title="B", folder_path=str(show_b), created_at=now, updated_at=now)
        m = StandaloneMovie(title="Film", file_path=movie, created_at=now, updated_at=now)
        db.session.add_all([a, b, m])
        db.session.commit()
        from db.standalone import upsert_watched_folder

        # Standalone movies must lie in a watched folder (the movie resolver's rule).
        upsert_watched_folder(str(movies))
        return a.id


def test_bulk_series_scope_standalone_mode_uses_series_folder(client, tmp_path, monkeypatch):
    """Library page's per-series bulk sync sends scope='series' — without Sonarr
    the id is a standalone series id."""
    monkeypatch.setattr("sonarr_client.get_sonarr_client", lambda *a, **kw: None)
    series_id = _bulk_standalone_library(client, tmp_path)
    with patch("routes.video_sync._submit_sync") as mock_submit:
        resp = client.post(
            "/api/v1/tools/auto-sync/bulk", json={"scope": "series", "series_id": series_id}
        )
    assert resp.status_code == 202
    data = resp.get_json()
    assert data["videos_considered"] == {"standalone": 1}
    assert data["queued"] == data["total_items"] == 1
    assert mock_submit.call_args.args[4].endswith("a01.mkv")


def test_bulk_library_scope_standalone_mode_includes_series_and_movies(
    client, tmp_path, monkeypatch
):
    """scope='library' without Sonarr covers standalone series and movie files
    (movies have file_path, not folder_path, and were silently skipped)."""
    monkeypatch.setattr("sonarr_client.get_sonarr_client", lambda *a, **kw: None)
    _bulk_standalone_library(client, tmp_path)
    with patch("routes.video_sync._submit_sync") as mock_submit:
        resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "library"})
    assert resp.status_code == 202
    data = resp.get_json()
    assert data["videos_considered"]["standalone"] == 3
    assert data["queued"] == 3
    import os

    videos = {os.path.basename(c.args[4]) for c in mock_submit.call_args_list}
    assert videos == {"a01.mkv", "b01.mkv", "film.mkv"}


def test_bulk_series_scope_with_sonarr_ignores_standalone(client, monkeypatch):
    monkeypatch.setattr("sonarr_client.get_sonarr_client", lambda *a, **kw: object())
    with (
        patch("routes.video_sync._bulk_videos_from_sonarr", return_value=[]) as mock_sonarr,
        patch("routes.video_sync._bulk_videos_from_standalone") as mock_sa,
    ):
        resp = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "series", "series_id": 3})
    assert resp.status_code == 202
    mock_sonarr.assert_called_once_with(3, None)
    mock_sa.assert_not_called()
