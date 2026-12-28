"""Embedded subtitle selection and safe application of manual sync jobs."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

URL = "/api/v1/tools/video-sync"
SRT = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"


@pytest.fixture
def request_data(tmp_path, monkeypatch):
    sub = tmp_path / "example.fr.srt"
    video = tmp_path / "example.mkv"
    video.touch()
    sub.write_text(SRT)
    streams = [
        {"index": 0, "codec_type": "video"},
        {"index": 1, "codec_type": "audio"},
        {"index": 2, "codec_type": "subtitle", "codec_name": "subrip"},
        {"index": 3, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"},
        {"index": 4, "codec_type": "subtitle", "codec_name": "ass"},
    ]
    monkeypatch.setattr("ass_utils.get_media_streams", lambda video: {"streams": streams})
    monkeypatch.setattr("routes.video_sync._executor.submit", lambda fn: fn())
    return dict(file_path=str(sub), video_path=str(video), engine="alass", reference_track_index=2)


@pytest.mark.parametrize("compare", [True, False])
def test_reference_track_selected_by_absolute_id(client, request_data, monkeypatch, compare):
    used = []

    def extract(video, info, path):
        used.append((info["sub_index"], Path(path)))
        Path(path).write_text(SRT)

    def verify(path, ref):
        assert Path(ref).read_text() == SRT
        return {"engine": "alass", "output_path": path}

    monkeypatch.setattr("ass_utils.extract_subtitle_stream", extract)
    monkeypatch.setattr("services.video_sync.sync_with_alass", verify)
    if compare:

        def preview(path, **kwargs):
            verify(path, kwargs["reference_path"])
            return {"any_output": True}

        monkeypatch.setattr("services.sync_preview.sync_compare", preview)
        assert client.post(URL + "/compare", json=request_data).status_code == 200
    else:
        response = client.post(URL, json=request_data)
        assert response.status_code == 202
        job = client.get(URL + "/" + response.json["job_id"])
        assert job.json["status"] == "completed"
    assert len(used) == 1
    assert used[0][0] == 0
    assert not used[0][1].exists()


@pytest.mark.parametrize("index", [1, 3, 98, -1, True, "2"])
def test_invalid_or_non_text_reference_cannot_run(client, request_data, monkeypatch, index):
    extract = Mock()
    sync = Mock(return_value={"engine": "alass"})
    monkeypatch.setattr("ass_utils.extract_subtitle_stream", extract)
    monkeypatch.setattr("services.video_sync.sync_with_alass", sync)
    request_data["reference_track_index"] = index
    response = client.post(URL, json=request_data)
    if response.status_code == 202:
        job = client.get(URL + "/" + response.json["job_id"])
        assert job.json["status"] == "failed"
    else:
        assert response.status_code in (400, 404)
    extract.assert_not_called()
    sync.assert_not_called()


def test_failed_extraction_cleans_temporary_reference(client, request_data, monkeypatch):
    used = []

    def extract(video, info, path):
        used.append(Path(path))
        Path(path).write_text("partial")
        raise RuntimeError("interrupted")

    monkeypatch.setattr("ass_utils.extract_subtitle_stream", extract)
    client.post(URL, json=request_data)
    assert len(used) == 1 and not used[0].exists()


def test_alass_rejects_empty_output(tmp_path, monkeypatch):
    from services import video_sync

    sub = tmp_path / "title.en.srt"
    sub.write_text(SRT)
    monkeypatch.setattr(video_sync.shutil, "which", lambda binary: binary)
    monkeypatch.setattr(video_sync.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    with pytest.raises(RuntimeError):
        video_sync.sync_with_alass(str(sub), str(tmp_path / "ref.srt"))
    assert sub.read_text() == SRT


def test_bulk_reports_real_counts_including_rejections(client, request_data, monkeypatch):
    from services.video_sync import SyncShiftRejectedError

    video = Path(request_data["video_path"])
    video.with_suffix(".de.srt").write_text(SRT)
    monkeypatch.setattr("routes.video_sync._bulk_videos_from_sonarr", lambda *a, **k: [str(video)])
    monkeypatch.setattr("sonarr_client.get_sonarr_client", lambda *a, **k: object())

    def sync(path, video_path):
        if path.endswith(".fr.srt"):
            raise SyncShiftRejectedError("rejected", 90000)
        return {"engine": "ffsubsync"}

    monkeypatch.setattr("services.video_sync.sync_with_ffsubsync", sync)
    response = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "library"})
    assert response.status_code == 202
    status = client.get(URL + "/" + response.json["job_id"])
    assert status.json["status"] == "completed"
    assert status.json["result"] == {"completed": 1, "failed": 1, "total": 2}


@pytest.mark.parametrize("suffix", ["", "/bulk"])
def test_auto_sync_refuses_alass_without_reference(client, request_data, suffix):
    response = client.post("/api/v1/tools/auto-sync" + suffix, json=request_data)
    assert response.status_code == 400
    assert "reference" in response.json["error"]


def test_bulk_skips_manually_edited_and_non_dialogue_files(client, request_data, monkeypatch):
    video = Path(request_data["video_path"])
    for suffix in [".en.forced.srt", ".de.srt", ".en.song.srt", ".de-en.combined.srt"]:
        video.with_suffix(suffix).write_text(SRT)
    monkeypatch.setattr("routes.video_sync._bulk_videos_from_sonarr", lambda *a, **k: [str(video)])
    from db.quality import mark_user_modified

    with client.application.app_context():
        mark_user_modified(str(video.with_suffix(".de.srt")))
    monkeypatch.setattr("sonarr_client.get_sonarr_client", lambda *a, **k: object())
    submit = Mock()
    monkeypatch.setattr("routes.video_sync._submit_sync", submit)
    response = client.post("/api/v1/tools/auto-sync/bulk", json={"scope": "library"})
    assert response.json["queued"] == 1
    assert submit.call_args.args[3].endswith(".fr.srt")
