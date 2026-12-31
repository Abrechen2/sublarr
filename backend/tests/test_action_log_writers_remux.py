"""Remux actions and backup purges record themselves in the action log (package C)."""

from __future__ import annotations

import json
import os
import time
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def spy(monkeypatch):
    import routes.remux as remux_mod

    calls = []
    monkeypatch.setattr(remux_mod, "record_action", lambda action, **kw: calls.append((action, kw)))
    return calls


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def test_strip_job_records_track_stripped_with_the_container_backup(client, spy, tmp_path):
    import routes.remux as remux_mod

    bak = tmp_path / f"ep.mkv.{int(time.time())}.bak"
    bak.write_bytes(b"x")
    with (
        patch("routes.remux.remove_subtitle_stream", return_value=str(bak)),
        patch("routes.remux._arr_pause"),
    ):
        remux_mod._run_remux("job-1", "/media/ep.mkv", 3, 1, ep_id=42, language="eng")

    assert len(spy) == 1
    action, kw = spy[0]
    assert action == "track_stripped"
    assert kw["trigger"] == "manual"
    assert kw["file_path"] == "/media/ep.mkv"
    assert kw["episode_id"] == 42
    assert kw["language"] == "eng"
    assert kw["undo_kind"] == "remux_bak"
    assert kw["undo_ref"] == str(bak)
    assert kw["undo_expires_at"] is not None


def test_failed_strip_records_nothing(client, spy):
    import routes.remux as remux_mod
    from remux import RemuxError

    with (
        patch("routes.remux.remove_subtitle_stream", side_effect=RemuxError("x")),
        patch("routes.remux._arr_pause"),
    ):
        remux_mod._run_remux("job-1", "/media/ep.mkv", 3, 1)
    assert spy == []


def test_set_default_records_default_track_set(client, spy):
    streams = {
        "streams": [
            {"index": 0, "codec_type": "video"},
            {"index": 1, "codec_type": "audio", "tags": {"language": "jpn"}},
        ]
    }
    with (
        patch("routes.remux._get_video_path", return_value="/media/x.mkv"),
        patch("routes.remux.file_identity", return_value=(1, 2, 3, 4)),
        patch("routes.remux.os.path.exists", return_value=True),
        patch("routes.remux.get_media_streams", return_value=streams),
        patch("subprocess.run", return_value=MagicMock(returncode=0, stderr="")),
    ):
        assert client.post("/api/v1/library/episodes/5/tracks/1/set-default").status_code == 200
    action, kw = spy[0]
    assert action == "default_track_set"
    assert kw["episode_id"] == 5
    assert kw["language"] == "jpn"
    assert kw["params"] == {"index": 1, "codec_type": "audio"}
    assert "undo_kind" not in kw


def test_restore_and_delete_record_their_rows(client, spy):
    with (
        patch("routes.remux._trash_paths", return_value=["/safe/trash"]),
        patch("routes.remux._media_paths", return_value=["/media"]),
        patch("routes.remux.is_safe_path", return_value=True),
        patch("routes.remux.os.path.exists", return_value=True),
        patch("remux.backup_cleanup.read_origin", return_value="/media/ep.mkv"),
        patch("remux.backup_cleanup.restore_backup_file"),
        patch("routes.remux.os.remove"),
    ):
        client.post(
            "/api/v1/remux/backups/restore",
            json={"backup_path": "/safe/trash/ep.bak", "video_path": "/media/ep.mkv"},
        )
        client.post("/api/v1/remux/backups/delete", json={"backup_path": "/safe/trash/x.bak"})
    assert [(a, kw["file_path"]) for a, kw in spy] == [
        ("remux_restored", "/media/ep.mkv"),
        ("deleted", "/safe/trash/x.bak"),
    ]
    assert spy[1][1]["summary_key"] == "remux_backup_deleted"


def test_remux_backup_purge_writes_one_summary_row(app_ctx, tmp_path):
    from remux.backup_cleanup import cleanup_old_backups

    old = int(time.time()) - 30 * 86400
    for n in range(3):
        (tmp_path / f"ep{n}.mkv.{old}.bak").write_bytes(b"x")
    result = cleanup_old_backups([str(tmp_path)], 7)
    assert len(result["deleted"]) == 3

    rows = _rows()
    assert [(r.action, r.summary_key) for r in rows] == [("backups_pruned", "remux_backups_pruned")]
    assert json.loads(rows[0].params_json) == {"count": 3, "retention_days": 7}


def test_nothing_purged_records_nothing(app_ctx, tmp_path):
    from remux.backup_cleanup import cleanup_old_backups
    from services.subtitle_backups import cleanup_subtitle_baks

    cleanup_old_backups([str(tmp_path)], 7)
    cleanup_subtitle_baks([str(tmp_path)], older_than_days=30)
    assert _rows() == []


def test_subtitle_bak_purge_writes_one_summary_row(app_ctx, tmp_path):
    from services.subtitle_backups import cleanup_subtitle_baks

    folder = tmp_path / "Show" / ".sublarr" / "backups"
    folder.mkdir(parents=True)
    bak = folder / "ep.de.bak.srt"
    bak.write_text("x")
    old = time.time() - 60 * 86400
    os.utime(bak, (old, old))

    dry = cleanup_subtitle_baks([str(tmp_path)], older_than_days=30, dry_run=True)
    assert dry["deleted"] and _rows() == []

    cleanup_subtitle_baks([str(tmp_path)], older_than_days=30)
    rows = _rows()
    assert [(r.action, r.summary_key) for r in rows] == [
        ("backups_pruned", "subtitle_backups_pruned")
    ]
    assert json.loads(rows[0].params_json)["count"] == 1


# --- routes/tracks.py: extraction from the container ------------------------


@pytest.fixture
def tracks_spy(monkeypatch):
    import routes.tracks as tracks_mod

    calls = []
    monkeypatch.setattr(
        tracks_mod, "record_action", lambda action, **kw: calls.append((action, kw))
    )
    return calls


def test_single_track_extract_records_extracted(client, tracks_spy):
    from tests.test_routes_tracks import SAMPLE_STREAMS

    with (
        patch("routes.tracks._get_video_path", return_value="/media/ep.mkv"),
        patch("os.path.exists", return_value=True),
        patch("routes.tracks.get_media_streams", return_value={"streams": SAMPLE_STREAMS}),
        patch("routes.tracks.extract_subtitle_stream"),
        patch("services.processing_pipeline.process_new_sidecar"),
    ):
        resp = client.post("/api/v1/library/episodes/7/tracks/2/extract", json={"language": "jpn"})
    assert resp.status_code == 200
    action, kw = tracks_spy[0]
    assert action == "extracted"
    assert kw["file_path"] == resp.get_json()["output_path"]
    assert kw["episode_id"] == 7
    assert kw["language"] == "ja"
    assert "undo_kind" not in kw


def test_series_batch_extract_records_one_row_per_video(client, tracks_spy, tmp_path):
    video = tmp_path / "ep01.mkv"
    video.write_bytes(b"fixture")
    bak = tmp_path / f"ep01.mkv.{int(time.time())}.bak"
    bak.write_bytes(b"x")
    mock_client = MagicMock()
    mock_client.get_episode_files_by_series.return_value = {1: {"path": str(video)}}
    mock_client.get_series_by_id.return_value = {"title": "Test Anime"}
    streams = [
        {
            "index": 0,
            "codec_type": "subtitle",
            "codec_name": "ass",
            "tags": {"language": "jpn"},
            "disposition": {},
        }
    ]
    extracted = {"done": False}

    def _exists(path):
        return path == str(video) or extracted["done"]

    with (
        patch("sonarr_client.get_sonarr_client", return_value=mock_client),
        patch("routes.tracks.map_path", side_effect=lambda p: p),
        patch("remux.get_media_streams", return_value={"streams": streams}),
        patch(
            "routes.tracks.extract_subtitle_stream",
            side_effect=lambda *a: extracted.update(done=True),
        ),
        patch("routes.tracks.remove_subtitle_streams", return_value=str(bak)),
        patch("routes.tracks.emit_event"),
        patch("routes.tracks.os.path.exists", side_effect=_exists),
        patch("routes.tracks.os.path.getsize", return_value=500),
        patch("db.jobs.create_job", return_value={"id": "abc123"}),
        patch("db.jobs.update_job"),
        patch("routes.tracks.submit_background") as mock_submit,
    ):
        client.post("/api/v1/library/series/1/batch-extract-tracks")
        fn, app = mock_submit.call_args[0][:2]
        fn(app)

    rows = [(a, kw) for a, kw in tracks_spy if a == "extracted"]
    assert len(rows) == 1
    kw = rows[0][1]
    assert kw["file_path"] == str(video)
    assert kw["params"] == {"extracted_count": 1, "stripped": True}
    assert kw["undo_kind"] == "remux_bak" and kw["undo_ref"] == str(bak)
