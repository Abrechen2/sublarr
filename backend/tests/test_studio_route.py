import errno
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from routes import video
from services import studio_export, studio_preview


@pytest.fixture
def scene(tmp_path, monkeypatch):
    folder = tmp_path / "media"
    folder.mkdir()
    path = folder / "test.mkv"
    path.touch()
    monkeypatch.setattr(video, "map_path", lambda name: name)
    settings = SimpleNamespace(studio_enabled=True, media_path=str(folder))
    monkeypatch.setattr(video, "get_settings", lambda: settings)
    render = Mock(return_value=b"movie")
    monkeypatch.setattr(studio_preview, "scene_clip", render)
    return path, settings, render


def test_studio_access_and_bounds(client, scene):
    path, settings, render = scene

    def send(**params):
        return client.post(
            "/api/v1/studio/preview", json={"path": str(path), "start_ms": 1500, **params}
        )

    settings.studio_enabled = False
    assert send().status_code == 403
    settings.studio_enabled = True
    assert send(start_ms=-1).status_code == 400
    assert send(start_ms=True).status_code == 400
    assert send(audio=-1).status_code == 400
    assert send(path=str(path.parent.parent / "other.mkv")).status_code == 403
    assert send(path=str(path.with_suffix(".txt"))).status_code == 404
    render.assert_not_called()
    reply = send(audio=1)
    assert reply.data == b"movie"
    assert reply.mimetype == "video/webm"
    assert "no-store" in reply.headers["Cache-Control"]
    render.assert_called_once_with(path, 1500, 1)


def test_studio_toggle(client):
    url = "/api/v1/config"
    assert client.get(url).get_json()["studio_enabled"] is False
    assert client.put(url, json={"studio_enabled": True}).status_code == 200
    assert client.get(url).get_json()["studio_enabled"] is True


def test_duration_only_for_authorized_media(client, scene, monkeypatch):
    path, settings, _ = scene
    probe = Mock(return_value=124500)
    monkeypatch.setattr(studio_preview, "media_duration_ms", probe)
    url = "/api/v1/studio/preview"
    body = {"path": str(path), "start_ms": 0, "include_duration": True}
    settings.studio_enabled = False
    assert client.post(url, json=body).status_code == 403
    probe.assert_not_called()
    settings.studio_enabled = True
    assert client.post(url, json=body).headers["X-Studio-Duration-Ms"] == "124500"
    probe.assert_called_once_with(path)
    probe.return_value = None
    assert "X-Studio-Duration-Ms" not in client.post(url, json=body).headers


def test_studio_voice_only_authorized_window(client, scene, monkeypatch):
    from services import studio_models
    from whisper.base import TranscriptionResult

    path, settings, _ = scene
    url = "/api/v1/studio/transcribe"
    body = dict(path=str(path), start_ms=200, end_ms=2300, audio=1, backend="test", language="ja")
    monkeypatch.setattr(
        studio_models, "options", lambda: {"speech": [{"id": "test", "local": True}]}
    )
    backend = Mock()
    monkeypatch.setattr(studio_models, "speech_backend", lambda *_: backend)
    fn = Mock(return_value=TranscriptionResult(srt_content="draft"))
    monkeypatch.setattr(studio_preview, "transcribe_selection", fn)
    for change in (
        dict(end_ms=100000),
        dict(backend="local:bad"),
        dict(audio=True),
        dict(language=""),
    ):
        assert client.post(url, json=body | change).status_code == 400
    assert (
        client.post(url, json=body | dict(path=str(path.parent.parent / "out.mkv"))).status_code
        == 403
    )
    settings.studio_enabled = False
    assert client.post(url, json=body).status_code == 403
    fn.assert_not_called()
    settings.studio_enabled = True
    assert client.post(url, json=body).get_json() == {"srt": "draft", "duration": None}
    fn.assert_called_once_with(
        path, audio_index=1, start_ms=200, end_ms=2300, language="ja", backend=backend
    )


def test_studio_translate_only_selected_backend(client, scene, monkeypatch):
    from services import studio_models
    from translation.base import TranslationResult

    _, settings, _ = scene
    url = "/api/v1/studio/translate"
    body = dict(
        backend="test", source="en", target="de", lines=["Where are you?"], before=["Wait!"]
    )
    monkeypatch.setattr(
        studio_models,
        "options",
        lambda: {"translation": [{"id": "test", "limit": 2, "local": True}]},
    )
    manager = Mock()
    monkeypatch.setattr(studio_models, "get_translation_manager", lambda: manager)
    fn = manager.get_backend.return_value.translate_batch
    fn.return_value = TranslationResult(translated_lines=["Wo bist du?"])
    settings.studio_enabled = False
    assert client.post(url, json=body).status_code == 403
    assert client.get("/api/v1/studio/models").status_code == 403
    settings.studio_enabled = True
    for change in (
        dict(backend="unknown"),
        dict(lines=["hi"] * 3),
        dict(target="en"),
        dict(before=[3]),
    ):
        assert client.post(url, json=body | change).status_code == 400
    fn.assert_not_called()
    assert client.post(url, json=body).get_json()["lines"] == [
        dict(text="Wo bist du?", review=False)
    ]
    fn.assert_called_once_with(body["lines"], "en", "de", lookback=["Wait!"], lookahead=[])
    for lines in ([], ["{bad}"], [""], ["a", "b"]):
        fn.return_value = TranslationResult(translated_lines=lines)
        assert client.post(url, json=body).status_code == 422
    fn.return_value = TranslationResult(translated_lines=body["lines"])
    assert client.post(url, json=body).get_json()["lines"][0]["review"]


def test_studio_export_conflict_restore_and_undo(client, scene, tmp_path):
    path, settings, _ = scene
    settings.config_dir = str(tmp_path / "private")
    base = dict(path=str(path), start_ms=0, lang="de", format="srt", role="dialog")

    def call(op, **extra):
        return client.post("/api/v1/studio/export", json=base | dict(operation=op) | extra)

    assert call("inspect", lang="../other").status_code == 400
    target = path.with_name("test.studio.de.srt")
    text = "1\n00:00:00,000 --> 00:00:01,000\nGuten Tag\n"
    v = call("inspect").json["version"]
    r = call("save", version=v, content=text).json
    assert target.read_text() == text
    assert call("save", version=v, content=text).status_code == 409
    assert call("undo", receipt=r["receipt"]).status_code == 200
    assert not target.exists()
    target.write_bytes(b"old")
    v = call("inspect").json["version"]
    assert call("save", version=v, content=text).status_code == 409
    r = call("save", version=v, content=text, replace=True).json
    assert call("undo", receipt=r["receipt"]).status_code == 200
    assert target.read_bytes() == b"old"
    v = call("inspect").json["version"]
    r = call("save", version=v, content=text, replace=True).json
    target.write_bytes(b"foreign change")
    assert call("undo", receipt=r["receipt"]).status_code == 409
    assert target.read_bytes() == b"foreign change"
    target.unlink()
    target.symlink_to(path)
    assert call("inspect").status_code == 409
    assert path.read_bytes() == b""


def test_studio_export_on_share_without_hard_links(client, scene, tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr("os.link", refuse)
    target = tmp_path / "episode.studio.de.srt"
    media = tmp_path / "episode.mkv"
    media.write_bytes(b"video")

    studio_export._write(target, b"first", lambda: None, True)
    assert target.read_bytes() == b"first"

    with pytest.raises(FileExistsError):
        studio_export._write(target, b"second", lambda: None, True)
    assert target.read_bytes() == b"first"
    assert not list(tmp_path.glob(".studio-*"))


def test_studio_picture_routes(client, scene, monkeypatch):
    from services import studio_frame

    path, settings, _ = scene
    url = "/api/v1/studio/frame"
    data = dict(path=str(path), start_ms=30)
    fake = Mock(return_value=b"PNG")
    monkeypatch.setattr(studio_frame, "frame", fake)
    settings.studio_enabled = False
    assert client.post(url, json=data).status_code == 403
    settings.studio_enabled = True
    assert client.post(url, json=data | dict(script="x" * 250001)).status_code == 400
    fake.assert_not_called()
    assert client.post(url, json=data).data == b"PNG"
    assert studio_frame.region(SimpleNamespace(width=100, height=100), [10, 20, 30, 40]) == (
        10,
        20,
        40,
        60,
    )
    with pytest.raises(ValueError):
        studio_frame.region(SimpleNamespace(), [20, 10, 90, 30])


def test_studio_font_coverage(monkeypatch):
    from types import SimpleNamespace

    from services import studio_frame

    monkeypatch.setattr(
        studio_frame, "run", lambda *a, **kw: SimpleNamespace(stdout=b"Example\n20-7e 65e5")
    )
    assert studio_frame.font_coverage("Test", "ABC 日本本") == {
        "family": "Example",
        "missing": "本",
    }
    import pytest

    with pytest.raises(ValueError):
        studio_frame.font_coverage("invalid:family", "ABC")


def test_studio_voice_only_requests_word_timing_with_a_capable_model(client, scene, monkeypatch):
    from services import studio_models
    from whisper.base import TranscriptionResult

    path, _, _ = scene
    url = "/api/v1/studio/transcribe"
    body = dict(path=str(path), start_ms=100, end_ms=2900, audio=1, backend="test", language="de")
    option = dict(id="test", local=True, word_timestamps=True)
    monkeypatch.setattr(studio_models, "options", lambda: {"speech": [option]})
    backend = Mock()
    factory = Mock(return_value=backend)
    monkeypatch.setattr(studio_models, "speech_backend", factory)
    fn = Mock(return_value=TranscriptionResult(srt_content="draft"))
    monkeypatch.setattr(studio_preview, "transcribe_selection", fn)
    assert client.post(url, json=body | dict(word_timestamps=True, vad=False)).status_code == 200
    factory.assert_called_with("test", False)
    assert fn.call_args.kwargs["word_timestamps"] is True
    option["word_timestamps"] = False
    assert client.post(url, json=body | dict(word_timestamps=True)).status_code == 200
    factory.assert_called_with("test", True)
    assert not fn.call_args.kwargs.get("word_timestamps")
    assert client.post(url, json=body | dict(language="jpn")).status_code == 200
    assert fn.call_args.kwargs["language"] == "ja"
    assert client.post(url, json=body | dict(language="und")).status_code == 400


def test_studio_info_exposes_normalized_audio_languages_for_movie_projects(
    client, scene, monkeypatch
):
    path, _, _ = scene
    probe = Mock(
        return_value=SimpleNamespace(
            stdout=(
                b'{"format":{"duration":"54.23"},"streams":['
                b'{"tags":{"language":"jpn"}},{"tags":{"language":"ger"}},{}]}'
            )
        )
    )
    monkeypatch.setattr(studio_preview, "run", probe)
    result = client.post(
        "/api/v1/studio/info", json=dict(path=str(path), start_ms=0, include_audio=True)
    )
    assert result.status_code == 200
    assert result.json["duration"] == 54230
    assert result.json["audio_languages"] == ["ja", "de", ""]
    probe.assert_called_once()


def test_studio_shares_whisper_capacity_but_timing_still_works(client, scene, monkeypatch):
    from services import studio_models, studio_sync
    from whisper.base import TranscriptionResult
    from whisper.queue import WhisperQueue

    path, _, _ = scene
    q = WhisperQueue(1)
    monkeypatch.setattr("whisper.queue._queue", q)
    body = dict(path=str(path), start_ms=100, end_ms=2900, audio=1, backend="test", language="de")
    option = dict(id="test", local=True, word_timestamps=True)
    monkeypatch.setattr(studio_models, "options", lambda: {"speech": [option]})
    factory = Mock()
    monkeypatch.setattr(studio_models, "speech_backend", factory)
    monkeypatch.setattr(
        studio_preview,
        "transcribe_selection",
        Mock(return_value=TranscriptionResult(srt_content="draft")),
    )
    sample = Mock(return_value={"speech_ms": 400})
    monkeypatch.setattr(studio_sync, "sample", sample)
    monkeypatch.setattr(
        studio_sync, "analyze", Mock(return_value={"kind": "uncertain", "rows": []})
    )
    with q.inference_slot():
        assert client.post("/api/v1/studio/transcribe", json=body).status_code == 429
        assert (
            client.post("/api/v1/studio/timing", json=body | {"sample": [100, 2900]}).status_code
            == 429
        )
        factory.assert_not_called()
        sample.assert_not_called()
        assert client.post("/api/v1/studio/timing", json=body).status_code == 200
    assert client.post("/api/v1/studio/transcribe", json=body).status_code == 200


def test_studio_replace_refuses_a_same_length_edit_with_restored_mtime(client, scene, tmp_path):
    import os

    path, settings, _ = scene
    settings.config_dir = str(tmp_path / "private")
    base = dict(path=str(path), start_ms=0, lang="de", format="srt", role="dialog")
    target = path.with_name("test.studio.de.srt")
    target.write_bytes(b"first")
    stat = target.stat()
    url = "/api/v1/studio/export"
    version = client.post(url, json=dict(base, operation="inspect")).json["version"]
    target.write_bytes(b"other")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    body = dict(
        base,
        operation="save",
        version=version,
        replace=True,
        content="1\n00:00:00,000 --> 00:00:01,000\nGuten Tag\n",
    )
    assert client.post(url, json=body).status_code == 409
    assert target.read_bytes() == b"other"


def test_studio_refuses_to_change_export_for_replaced_video(client, scene, tmp_path):
    import os

    path, settings, _ = scene
    settings.config_dir = str(tmp_path / "private")
    path.write_bytes(b"first")
    st = path.stat()
    url = "/api/v1/studio/export"
    base = dict(path=str(path), start_ms=0, lang="de", format="srt", role="dialog")
    version = client.post(url, json=dict(base, operation="inspect")).json["version"]
    path.write_bytes(b"other")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    body = dict(
        base,
        operation="save",
        version=version,
        content="1\n00:00:00,000 --> 00:00:01,000\nGuten Tag\n",
    )
    assert client.post(url, json=body).status_code == 409
    assert not path.with_name("test.studio.de.srt").exists()
