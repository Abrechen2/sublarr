"""An unreachable Sonarr or Radarr is 503, an unknown id stays 404.

VM test of 2.1.1-rc.3: with the first Sonarr disconnected, existing episodes
answered "not found" in the series page, search, upload and health scan.
"""

import io
from unittest.mock import patch

import pytest
import requests

from arr_errors import ArrUnavailableError, outages_raise
from radarr_client import RadarrClient
from sonarr_client import SonarrClient


def _response(status):
    response = requests.Response()
    response.status_code = status
    response._content = b"{}"
    return response


def _transport(outcome):
    def get(*_args, **_kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return _response(outcome)

    return get


OUTAGES = [
    requests.ConnectionError("refused"),
    requests.Timeout("slow"),
    401,
    429,
    500,
    503,
]


@pytest.fixture
def arr(monkeypatch):
    """Both clients, answering every GET with ``outcome``."""

    def configure(outcome):
        for module, client in (
            ("sonarr_client", SonarrClient("http://sonarr.test", "k")),
            ("radarr_client", RadarrClient("http://radarr.test", "k")),
        ):
            monkeypatch.setattr(f"{module}.get_with_checked_redirects", _transport(outcome))
            monkeypatch.setattr(f"{module}.time.sleep", lambda _s: None)
            monkeypatch.setattr(f"{module}.get_{module}", lambda *_a, c=client, **_k: c)

    return configure


@pytest.mark.parametrize("outcome", OUTAGES, ids=str)
@pytest.mark.parametrize("client", [SonarrClient, RadarrClient])
def test_client_raises_only_when_asked(arr, client, outcome):
    arr(outcome)
    instance = client("http://arr.test", "k")
    assert instance._get("/x/1") is None
    with outages_raise(), pytest.raises(ArrUnavailableError):
        instance._get("/x/1")
    assert instance._get("/x/1") is None


@pytest.mark.parametrize("client", [SonarrClient, RadarrClient])
def test_unknown_id_is_still_none(arr, client):
    arr(404)
    with outages_raise():
        assert client("http://arr.test", "k")._get("/x/1") is None


def _upload(client, kind):
    return client.post(
        f"/api/v1/library/{kind}/7/subtitles/upload",
        data={
            "language": "de",
            "file": (io.BytesIO(b"1\n00:00:01,000 --> 00:00:02,000\nHi\n"), "a.srt"),
        },
        content_type="multipart/form-data",
    )


REQUESTS = {
    "series": lambda c: c.get("/api/v1/library/series/7"),
    "episode search": lambda c: c.get("/api/v1/episodes/7/search-providers"),
    "episode search (wanted)": lambda c: c.post("/api/v1/episodes/7/search"),
    "episode health scan": lambda c: c.post("/api/v1/library/episodes/7/health/scan"),
    "episode upload": lambda c: _upload(c, "episodes"),
    "movie upload": lambda c: _upload(c, "movies"),
    "episode subtitles": lambda c: c.get("/api/v1/library/episodes/7/subtitles"),
    "movie subtitles": lambda c: c.get("/api/v1/library/movies/7/subtitles"),
    "episode tracks": lambda c: c.get("/api/v1/library/episodes/7/tracks"),
    "movie": lambda c: c.get("/api/v1/standalone/movies/7"),
}


@pytest.mark.parametrize("name", REQUESTS)
def test_outage_is_503_and_unknown_id_404(client, arr, name):
    arr(requests.ConnectionError("refused"))
    down = REQUESTS[name](client)
    arr(404)
    unknown = REQUESTS[name](client)
    assert (down.status_code, unknown.status_code) == (503, 404), (down.json, unknown.json)
    assert "not reachable" in down.get_json()["error"]


def test_subtitles_of_a_series(client, arr):
    arr(requests.ConnectionError("refused"))
    assert client.get("/api/v1/library/series/7/subtitles").status_code == 503
    deleted = client.post("/api/v1/library/series/7/subtitles/batch-delete", json={})
    assert deleted.status_code == 503


def test_batch_combine_reports_an_outage_per_item(client, arr):
    arr(requests.ConnectionError("refused"))
    response = client.post(
        "/api/v1/library/subtitles/combine-batch",
        json={"episode_ids": [7, 8], "languages": ["de", "en"]},
    )
    assert response.status_code == 200, response.json
    results = response.get_json()["results"]
    assert [(r["id"], r["status"]) for r in results] == [(7, "failed"), (8, "failed")]
    assert all("not reachable" in r["error"] for r in results)
