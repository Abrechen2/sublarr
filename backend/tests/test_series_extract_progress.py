"""Extracting a series' embedded tracks is not a translation.

The series "extract tracks" run used to write a ``jobs`` row, the table of
translation jobs, only so it showed up on the Activity page. It then appeared
there (and in the status bar) as a translation. Its progress now lives in the
in-memory run state that ``GET /system/running`` reads, as ``series_extract``.
"""

from unittest.mock import MagicMock, patch

SUB_STREAMS = [
    {
        "index": 0,
        "codec_type": "subtitle",
        "codec_name": "ass",
        "tags": {"language": "jpn"},
        "disposition": {},
    },
]


def _run_extract(client, tmp_path, on_extract):
    for name in ("ep01.mkv", "ep02.mkv"):
        (tmp_path / name).write_bytes(b"fixture")
    mock_client = MagicMock()
    mock_client.get_episode_files_by_series.return_value = {
        1: {"path": str(tmp_path / "ep01.mkv")},
        2: {"path": str(tmp_path / "ep02.mkv")},
    }
    mock_client.get_series_by_id.return_value = {"title": "Test Anime"}

    def _exists(path):
        return path.endswith(".mkv")

    with (
        patch("sonarr_client.get_sonarr_client", return_value=mock_client),
        patch("routes.tracks.map_path", side_effect=lambda p: p),
        patch("remux.get_media_streams", return_value={"streams": SUB_STREAMS}),
        patch("routes.tracks.extract_subtitle_stream", side_effect=on_extract),
        patch("routes.tracks.emit_event"),
        patch("routes.tracks.os.path.exists", side_effect=_exists),
        patch("routes.tracks.os.path.getsize", return_value=500),
        patch("db.jobs.create_job") as create_job,
        patch("routes.tracks.submit_background") as submit,
    ):
        resp = client.post("/api/v1/library/series/1/batch-extract-tracks")
        assert resp.status_code == 202
        fn, app = submit.call_args[0][0], submit.call_args[0][1]
        fn(app)
    return create_job


def _running(client) -> dict:
    resp = client.get("/api/v1/system/running")
    assert resp.status_code == 200
    return {t["id"]: t for t in resp.get_json()["tasks"]}


def test_series_extract_writes_no_translation_job(client, tmp_path):
    create_job = _run_extract(client, tmp_path, on_extract=lambda *a, **k: None)

    create_job.assert_not_called()


def test_series_extract_progress_is_listed_while_it_runs(client, tmp_path):
    seen: list[dict] = []

    def _on_extract(*_a, **_k):
        # Inside the background run's app context: call the view directly.
        from routes.system.running import running_tasks

        resp, _status = running_tasks()
        seen.append({t["id"]: t for t in resp.get_json()["tasks"]})

    _run_extract(client, tmp_path, on_extract=_on_extract)

    assert seen, "extraction ran"
    first = seen[0]
    assert "translation" not in first
    assert first["series_extract"]["total"] == 2
    assert first["series_extract"]["done"] == 0
    assert seen[-1]["series_extract"]["done"] == 1


def test_series_extract_is_gone_when_finished(client, tmp_path):
    _run_extract(client, tmp_path, on_extract=lambda *a, **k: None)

    assert "series_extract" not in _running(client)


def test_series_extract_is_gone_after_a_crash(client, tmp_path):
    def _boom(*_a, **_k):
        raise KeyboardInterrupt  # not caught by the per-track handlers

    try:
        _run_extract(client, tmp_path, on_extract=_boom)
    except KeyboardInterrupt:
        pass

    assert "series_extract" not in _running(client)
