from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from routes import video
from services import studio_preview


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
