"""Small-server and consent regressions for outside-Studio jobs."""

from unittest.mock import Mock, patch

import pytest


def test_backend_endpoint_change_turns_off_automatic_audio(client):
    url = "/api/v1/whisper"
    assert (
        client.put(
            url + "/config", json={"whisper_enabled": True, "whisper_auto_fallback": True}
        ).status_code
        == 200
    )
    assert (
        client.put(
            url + "/backends/config/subgen", json={"endpoint": "http://127.0.0.1:8082"}
        ).status_code
        == 200
    )
    assert not client.get(url + "/config").json["whisper_auto_fallback"]


def test_resizing_preserves_jobs_and_respects_new_limit(client, monkeypatch):
    from routes import whisper
    from whisper.queue import WhisperQueue

    queue = WhisperQueue(2)
    from db.config import save_config_entry

    with client.application.app_context():
        save_config_entry("max_concurrent_whisper", "2")
    monkeypatch.setattr("whisper.queue._queue", queue)
    response = client.put("/api/v1/whisper/config", json={"max_concurrent_whisper": 1})
    assert response.status_code == 200
    assert whisper._get_queue() is queue
    assert queue._max_concurrent == 1


@pytest.mark.parametrize("reply", [200, 307])
def test_subgen_streams_without_redirecting_or_loading_the_whole_movie(tmp_path, reply):
    from whisper.subgen_backend import SubgenBackend

    path = tmp_path / "speech.wav"
    path.write_bytes(b"RIFF" + b"A" * 600000)

    def post(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        upload = kwargs["data"]
        parts = list(upload)
        assert len(upload) == sum(map(len, parts))
        assert max(map(len, parts)) <= 128 * 1024
        assert path.read_bytes() in b"".join(parts)
        assert b'name="audio_file"' in parts[0]
        resp = Mock(status_code=reply)
        resp.iter_content.return_value = [
            "1\r\n00:00:00,000 --> 00:00:02,100\r\nТест\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nمرحبا\r\n".encode()
        ]
        return resp

    with patch("requests.post", side_effect=post) as send:
        result = SubgenBackend(endpoint="http://127.0.0.1:8989").transcribe(str(path), "ar")
    send.assert_called_once()
    assert result.success == (reply == 200)
    if reply == 200:
        assert result.segment_count == 2 and "مرحبا" in result.srt_content
    else:
        assert "307" in result.error


def test_dubtitle_samples_share_capacity_and_pin_the_destination(app_ctx, monkeypatch):
    from routes.whisper import _get_queue
    from services.dubtitle.detector import _build_dub_transcript_windows
    from whisper.base import TranscriptionResult

    queue = _get_queue()
    queue.set_limit(1)
    monkeypatch.setattr("translator._helpers._is_whisper_enabled", lambda: True)
    track = dict(language="eng", stream_index=0)
    monkeypatch.setattr("whisper.audio.select_audio_track", Mock(return_value=track))
    extract = Mock()
    monkeypatch.setattr("whisper.audio.extract_audio_window_to_wav", extract)
    manager = Mock()
    manager.transcribe.return_value = TranscriptionResult(success=False)
    monkeypatch.setattr("whisper.get_whisper_manager", lambda: manager)
    with queue.inference_slot():
        with pytest.raises(RuntimeError, match="Whisper busy"):
            _build_dub_transcript_windows("media.mkv", 300000)
        extract.assert_not_called()
        manager.transcribe.assert_not_called()
    _build_dub_transcript_windows("media.mkv", 300000)
    assert manager.transcribe.called
    for call in manager.transcribe.call_args_list:
        assert call.kwargs["expected_backend"] is manager.get_active_backend.return_value


def test_disabling_whisper_during_dubtitle_extraction_stops_audio(app_ctx, monkeypatch):
    from services.dubtitle.detector import _build_dub_transcript_windows

    enabled = Mock(return_value=True)
    monkeypatch.setattr("translator._helpers._is_whisper_enabled", enabled)
    track = dict(language="eng", stream_index=0)
    monkeypatch.setattr("whisper.audio.select_audio_track", Mock(return_value=track))

    def disable(*args, **kwargs):
        enabled.return_value = False

    monkeypatch.setattr("whisper.audio.extract_audio_window_to_wav", disable)
    manager = Mock()
    monkeypatch.setattr("whisper.get_whisper_manager", lambda: manager)
    assert _build_dub_transcript_windows("media.mkv", 300000) == []
    manager.transcribe.assert_not_called()


@pytest.mark.parametrize("installed", [False, True])
def test_local_recognizer_only_offered_when_installed(app_ctx, monkeypatch, installed):
    from db.config import save_config_entry
    from whisper import WhisperManager, _register_builtin_backends

    save_config_entry("whisper_backend", "faster_whisper")
    monkeypatch.setattr("whisper.faster_whisper_backend.HAS_FASTER_WHISPER", installed)
    manager = WhisperManager()
    _register_builtin_backends(manager)
    names = {item["name"] for item in manager.get_all_backends()}
    assert "subgen" in names
    assert ("faster_whisper" in names) == installed
    if not installed:
        assert manager.get_active_backend() is None
