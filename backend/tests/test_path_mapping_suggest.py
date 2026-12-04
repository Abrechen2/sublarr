"""Path-prefix suggestions derived from the media server's library locations."""

import os

import pytest

from services import path_mapping_suggest as pms


class FakeMediaServer:
    def __init__(self, folders, roots=None, fail=False):
        self._folders = folders
        self._roots = roots or []
        self._fail = fail

    def get_library_roots(self):
        if self._fail:
            raise RuntimeError("down")
        return self._roots

    def get_library_item_folders(self, limit=500):
        if self._fail:
            raise RuntimeError("down")
        return self._folders[:limit]


class FakeSonarr:
    def __init__(self, paths):
        self._paths = paths

    def get_series(self):
        return [{"path": p} for p in self._paths]


class FakeRadarr:
    def __init__(self, paths):
        self._paths = paths

    def get_movies(self):
        return [{"path": p} for p in self._paths]


def _series(folder):
    return {"folder": folder, "type": "series"}


def _movie(folder):
    return {"folder": folder, "type": "movie"}


def test_suggests_prefix_pair_with_both_paths_as_evidence():
    ms = {"Jellyfin": FakeMediaServer([_series("/data/tvshows/Show A (2020)")])}
    result = pms.collect_suggestions(ms, {"main": FakeSonarr(["/tv/Show A (2020)"])}, {})
    assert len(result["suggestions"]) == 1
    s = result["suggestions"][0]
    assert s["mapping"] == "/tv=/data/tvshows"
    assert s["remote"] == "/tv"
    assert s["local"] == "/data/tvshows"
    assert s["evidence"]["arr_path"] == "/tv/Show A (2020)"
    assert s["evidence"]["media_server_path"] == "/data/tvshows/Show A (2020)"
    assert s["evidence"]["media_server"] == "Jellyfin"
    assert s["evidence"]["source"] == "sonarr:main"


def test_movies_use_radarr():
    ms = {"Plex": FakeMediaServer([_movie("/media/movies/Film (1999)")])}
    result = pms.collect_suggestions(ms, {}, {"r": FakeRadarr(["/movies/Film (1999)"])})
    assert result["suggestions"][0]["mapping"] == "/movies=/media/movies"


def test_identical_prefixes_need_no_mapping():
    ms = {"J": FakeMediaServer([_series("/tv/Show")])}
    result = pms.collect_suggestions(ms, {"s": FakeSonarr(["/tv/Show"])}, {})
    assert result["suggestions"] == []
    assert result["reason"] == "already_identical"


def test_majority_wins_and_a_tie_is_skipped():
    ms = {
        "J": FakeMediaServer(
            [_series("/data/tv/A"), _series("/data/tv/B"), _series("/other/C")]
        )
    }
    arr = {"s": FakeSonarr(["/tv/A", "/tv/B", "/tv/C"])}
    result = pms.collect_suggestions(ms, arr, {})
    assert [s["mapping"] for s in result["suggestions"]] == ["/tv=/data/tv"]

    tie = {"J": FakeMediaServer([_series("/data/tv/A"), _series("/other/B")])}
    result = pms.collect_suggestions(tie, {"s": FakeSonarr(["/tv/A", "/tv/B"])}, {})
    assert result["suggestions"] == []


def test_no_common_folder_gives_no_guess():
    ms = {"J": FakeMediaServer([_series("/data/tv/Other")])}
    result = pms.collect_suggestions(ms, {"s": FakeSonarr(["/tv/Show"])}, {})
    assert result["suggestions"] == []
    assert result["reason"] == "no_matching_folders"


def test_unreachable_media_server_degrades_with_message():
    ms = {"J": FakeMediaServer([], fail=True)}
    result = pms.collect_suggestions(ms, {"s": FakeSonarr(["/tv/Show"])}, {})
    assert result["suggestions"] == []
    assert result["errors"] == [{"source": "J", "error": "media_server_unreachable"}]


def test_no_media_server_or_no_arr():
    assert pms.collect_suggestions({}, {"s": FakeSonarr(["/tv/A"])}, {})["reason"] == (
        "no_media_server"
    )
    ms = {"J": FakeMediaServer([_series("/d/A")])}
    assert pms.collect_suggestions(ms, {}, {})["reason"] == "no_arr"


def test_windows_style_paths_and_case():
    ms = {"E": FakeMediaServer([_series("\\\\nas\\media\\tv\\Show A")])}
    result = pms.collect_suggestions(ms, {"s": FakeSonarr(["D:\\TV\\show a"])}, {})
    assert result["suggestions"][0]["remote"] == "D:\\TV"
    assert result["suggestions"][0]["local"] == "\\\\nas\\media\\tv"


def test_local_exists_flag(tmp_path):
    real = tmp_path / "tv"
    (real / "Show").mkdir(parents=True)
    ms = {"J": FakeMediaServer([_series(str(real / "Show"))])}
    result = pms.collect_suggestions(ms, {"s": FakeSonarr(["/tv/Show"])}, {})
    assert result["suggestions"][0]["evidence"]["local_exists"] is True
    ms = {"J": FakeMediaServer([_series("/definitely/not/here/Show")])}
    result = pms.collect_suggestions(ms, {"s": FakeSonarr(["/tv/Show"])}, {})
    assert result["suggestions"][0]["evidence"]["local_exists"] is False


def test_nothing_is_saved(app_ctx):
    from db.config import get_config_entry

    before = get_config_entry("path_mapping")
    ms = {"J": FakeMediaServer([_series("/d/tv/A")])}
    pms.collect_suggestions(ms, {"s": FakeSonarr(["/tv/A"])}, {})
    assert get_config_entry("path_mapping") == before


class TestClients:
    def test_jellyfin_roots_and_folders(self, monkeypatch):
        from mediaserver.jellyfin import JellyfinEmbyServer

        srv = JellyfinEmbyServer(url="http://x", api_key="k")

        def fake_get(path, params=None, timeout=None):
            if path == "/Library/VirtualFolders":
                return [{"Name": "TV", "CollectionType": "tvshows", "Locations": ["/data/tv"]}]
            assert path == "/Items"
            return {
                "Items": [
                    {"Type": "Series", "Path": "/data/tv/Show"},
                    {"Type": "Movie", "Path": "/data/movies/Film (1999)/Film.mkv"},
                    {"Type": "Movie"},
                ]
            }

        monkeypatch.setattr(srv, "_get", fake_get)
        assert srv.get_library_roots() == ["/data/tv"]
        assert srv.get_library_item_folders() == [
            {"folder": "/data/tv/Show", "type": "series"},
            {"folder": "/data/movies/Film (1999)", "type": "movie"},
        ]

    def test_jellyfin_down_raises(self, monkeypatch):
        from mediaserver.jellyfin import JellyfinEmbyServer

        srv = JellyfinEmbyServer(url="http://x", api_key="k")
        monkeypatch.setattr(srv, "_get", lambda *a, **k: None)
        with pytest.raises(RuntimeError):
            srv.get_library_roots()

    def test_base_default_is_empty(self):
        from mediaserver.kodi import KodiServer

        k = KodiServer(url="http://x")
        assert k.get_library_roots() == []
        assert k.get_library_item_folders() == []
        assert os.sep  # keep os import used


def test_route_returns_suggestions(client, monkeypatch):
    ms = {"J": FakeMediaServer([_series("/data/tv/A")])}
    monkeypatch.setattr("routes.system.path_mapping._gather_clients", lambda: (ms, {"s": FakeSonarr(["/tv/A"])}, {}))
    body = client.get("/api/v1/path-mapping/suggest").get_json()
    assert body["suggestions"][0]["mapping"] == "/tv=/data/tv"


def test_gather_clients_works_without_configuration(app_ctx):
    from routes.system.path_mapping import _gather_clients

    assert _gather_clients() == ({}, {}, {})
