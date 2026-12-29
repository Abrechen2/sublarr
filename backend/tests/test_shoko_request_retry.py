"""How the Shoko client treats throttling and an unreachable server."""

from unittest.mock import MagicMock

import requests

from metadata import shoko_client


def _client(monkeypatch, *answers):
    monkeypatch.setattr(shoko_client.time, "sleep", MagicMock())
    client = shoko_client.ShokoClient("http://shoko.invalid", api_key="k")
    monkeypatch.setattr(client.session, "request", MagicMock(side_effect=list(answers)))
    return client


def _response(status, retry_after=None, body=b""):
    response = MagicMock(status_code=status, content=body)
    response.headers = {"Retry-After": retry_after} if retry_after else {}
    response.json.return_value = {"ok": True}
    return response


def test_waits_as_long_as_shoko_asks_and_tries_again(monkeypatch):
    client = _client(monkeypatch, _response(429, "7"), _response(200, body=b"{}"))

    assert client._get("/api/v3/File/1") == {"ok": True}
    shoko_client.time.sleep.assert_called_once_with(7)


def test_gives_up_when_shoko_keeps_throttling(monkeypatch):
    client = _client(monkeypatch, _response(429, "soon"), _response(429))

    assert client._get("/api/v3/File/1") is None
    shoko_client.time.sleep.assert_called_once_with(60)


def test_an_unreachable_server_is_tried_again_then_reported_as_no_answer(monkeypatch):
    client = _client(monkeypatch, requests.ConnectionError("down"), requests.Timeout())

    assert client._get("/api/v3/File/1") is None
    assert client.session.request.call_count == shoko_client.MAX_RETRIES


def test_an_empty_answer_counts_as_success(monkeypatch):
    client = _client(monkeypatch, _response(200))

    assert client._post("/api/v3/File/1/Rescan") == {}
