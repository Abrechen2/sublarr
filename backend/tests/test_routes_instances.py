"""API half of Forgejo #69: two Sonarr/Radarr instances that share ids."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from db.models.core import FansubPreference, SeriesSettings
from db.repositories.profiles import ProfileRepository
from db.wanted import upsert_wanted_item
from extensions import db
from library_cache import LibraryListCache

SONARR = [
    {"name": "Sonarr 1", "url": "http://s1", "api_key": "k"},
    {"name": "Sonarr 4K", "url": "http://s4", "api_key": "k"},
]
RADARR = [
    {"name": "Radarr 1", "url": "http://r1", "api_key": "k"},
    {"name": "Radarr 4K", "url": "http://r4", "api_key": "k"},
]


@pytest.fixture
def client(app_ctx):
    """A test client inside the app context, so tests can read the database."""
    return app_ctx.test_client()


@pytest.fixture
def two(client):
    with (
        patch("config.get_sonarr_instances", return_value=SONARR),
        patch("config.get_radarr_instances", return_value=RADARR),
    ):
        yield client


def _series_stub(sid: int, title: str):
    sonarr = MagicMock()
    sonarr.get_series_by_id.return_value = {
        "id": sid,
        "title": title,
        "year": 2024,
        "path": f"/media/{title}",
        "images": [],
        "tags": [],
        "status": "continuing",
        "overview": "",
    }
    sonarr.get_episodes.return_value = []
    sonarr.get_episode_files_by_series.return_value = {}
    sonarr.get_tags.return_value = []
    sonarr.library_cache = LibraryListCache()
    sonarr.get_library_info.return_value = [{"id": sid, "title": title, "tags": []}]
    return sonarr


def _clients(monkeypatch, by_name: dict):
    """Patch get_sonarr_client so each instance name returns its own stub."""
    seen: list = []

    def fake(name=None):
        seen.append(name)
        return by_name[name or SONARR[0]["name"]]

    monkeypatch.setattr("sonarr_client.get_sonarr_client", fake)
    return seen


def _profile(name):
    return ProfileRepository().create_profile(name, "en", "English", ["de"], ["German"])


def set_series_profile(series_id, profile_id, instance):
    ProfileRepository().set_series_profile(series_id, profile_id, instance)


# ---- /library/instances ---------------------------------------------------


def test_instances_endpoint_lists_names_default_and_webhook_paths(two):
    data = two.get("/api/v1/library/instances").get_json()
    assert data["sonarr"] == ["Sonarr 1", "Sonarr 4K"]
    assert data["radarr"] == ["Radarr 1", "Radarr 4K"]
    assert data["default"] == {"sonarr": "Sonarr 1", "radarr": "Radarr 1"}
    assert data["webhook_urls"]["sonarr"]["Sonarr 4K"] == (
        "/api/v1/webhook/sonarr?instance=Sonarr%204K"
    )
    assert data["webhook_urls"]["radarr"]["Radarr 1"] == (
        "/api/v1/webhook/radarr?instance=Radarr%201"
    )


def test_instances_endpoint_without_any_instance(client):
    with (
        patch("config.get_sonarr_instances", return_value=[]),
        patch("config.get_radarr_instances", return_value=[]),
    ):
        data = client.get("/api/v1/library/instances").get_json()
    assert data["sonarr"] == [] and data["radarr"] == []
    assert data["default"] == {"sonarr": None, "radarr": None}


# ---- library list ---------------------------------------------------------


def _wanted(series_id, episode_id, instance):
    upsert_wanted_item(
        item_type="episode",
        file_path=f"/m/{instance}/{episode_id}.mkv",
        title="t",
        season_episode="S01E01",
        sonarr_series_id=series_id,
        sonarr_episode_id=episode_id,
        target_language="de",
        instance_name=instance,
    )


def test_library_list_is_scoped_to_the_requested_instance(two, monkeypatch):
    by_name = {"Sonarr 1": _series_stub(7, "One"), "Sonarr 4K": _series_stub(7, "FourK")}
    seen = _clients(monkeypatch, by_name)
    monkeypatch.setattr("radarr_client.get_radarr_client", lambda *a, **kw: None)
    german, english = _profile("german"), _profile("english")
    set_series_profile(7, german, "Sonarr 1")
    set_series_profile(7, english, "Sonarr 4K")
    _wanted(7, 1, "Sonarr 1")
    _wanted(7, 2, "Sonarr 4K")
    _wanted(7, 3, "Sonarr 4K")

    default = two.get("/api/v1/library").get_json()["series"][0]
    fourk = two.get("/api/v1/library?sonarr_instance=Sonarr%204K").get_json()["series"][0]

    assert (default["title"], default["profile_name"], default["missing_count"]) == (
        "One",
        "german",
        1,
    )
    assert (fourk["title"], fourk["profile_name"], fourk["missing_count"]) == (
        "FourK",
        "english",
        2,
    )
    assert default["instance"] == "Sonarr 1" and fourk["instance"] == "Sonarr 4K"
    assert "Sonarr 1" in seen and "Sonarr 4K" in seen


def test_library_list_unknown_instance_is_the_default(two, monkeypatch):
    by_name = {"Sonarr 1": _series_stub(7, "One"), "Sonarr 4K": _series_stub(7, "FourK")}
    _clients(monkeypatch, by_name)
    monkeypatch.setattr("radarr_client.get_radarr_client", lambda *a, **kw: None)
    data = two.get("/api/v1/library?sonarr_instance=Nope").get_json()
    assert data["series"][0]["title"] == "One"
    assert data["series"][0]["instance"] == "Sonarr 1"


def test_library_list_radarr_instance_tags_movies(two, monkeypatch):
    movies = {"Radarr 1": MagicMock(), "Radarr 4K": MagicMock()}
    for m in movies.values():
        m.library_cache = LibraryListCache()
    movies["Radarr 1"].get_library_info.return_value = [{"id": 3, "title": "A"}]
    movies["Radarr 4K"].get_library_info.return_value = [{"id": 3, "title": "B"}]
    monkeypatch.setattr("sonarr_client.get_sonarr_client", lambda *a, **kw: None)
    monkeypatch.setattr(
        "radarr_client.get_radarr_client", lambda name=None: movies[name or "Radarr 1"]
    )
    default = two.get("/api/v1/library").get_json()["movies"][0]
    fourk = two.get("/api/v1/library?radarr_instance=Radarr%204K").get_json()["movies"][0]
    assert (default["title"], default["instance"]) == ("A", "Radarr 1")
    assert (fourk["title"], fourk["instance"]) == ("B", "Radarr 4K")


def test_single_instance_library_stays_unscoped(client, monkeypatch):
    """One instance: the counts are not filtered, whatever the wanted item's instance says."""
    with (
        patch(
            "config.get_sonarr_instances",
            return_value=[{"name": "Only", "url": "http://o", "api_key": "k"}],
        ),
        patch("config.get_radarr_instances", return_value=[]),
    ):
        monkeypatch.setattr(
            "sonarr_client.get_sonarr_client", lambda name=None: _series_stub(7, "S")
        )
        monkeypatch.setattr("radarr_client.get_radarr_client", lambda *a, **kw: None)
        _wanted(7, 1, "Renamed Long Ago")
        series = client.get("/api/v1/library").get_json()["series"][0]
    assert series["missing_count"] == 1


# ---- series detail and settings -------------------------------------------


def test_series_detail_uses_the_instance_client_and_profile(two, monkeypatch):
    by_name = {"Sonarr 1": _series_stub(7, "One"), "Sonarr 4K": _series_stub(7, "FourK")}
    _clients(monkeypatch, by_name)
    set_series_profile(7, _profile("german"), "Sonarr 1")
    set_series_profile(7, _profile("english"), "Sonarr 4K")

    default = two.get("/api/v1/library/series/7").get_json()
    fourk = two.get("/api/v1/library/series/7?instance=Sonarr%204K").get_json()
    unknown = two.get("/api/v1/library/series/7?instance=Nope").get_json()

    assert (default["title"], default["profile_name"]) == ("One", "german")
    assert (fourk["title"], fourk["profile_name"], fourk["instance"]) == (
        "FourK",
        "english",
        "Sonarr 4K",
    )
    assert unknown["title"] == "One"


def test_absolute_order_is_stored_per_instance(two):
    resp = two.put(
        "/api/v1/library/series/7/settings?instance=Sonarr%204K", json={"absolute_order": True}
    )
    assert resp.status_code == 200
    rows = {(r.instance_name, r.sonarr_series_id) for r in db.session.query(SeriesSettings)}
    assert rows == {("Sonarr 4K", 7)}


def test_processing_config_is_stored_per_instance(two):
    resp = two.patch(
        "/api/v1/library/series/7/processing-config?instance=Sonarr%204K",
        json={"hi_removal": True},
    )
    assert resp.status_code == 200
    two.patch("/api/v1/library/series/7/processing-config", json={"hi_removal": False})
    by_scope = {r.instance_name: r.processing_config for r in db.session.query(SeriesSettings)}
    assert set(by_scope) == {"Sonarr 4K", ""}
    assert "true" in by_scope["Sonarr 4K"].lower() and "false" in by_scope[""].lower()


def test_fansub_prefs_are_per_instance(two):
    body = {"preferred_groups": ["A"], "excluded_groups": [], "bonus": 5}
    two.put("/api/v1/series/7/fansub-prefs?instance=Sonarr%204K", json=body)
    assert {r.instance_name for r in db.session.query(FansubPreference)} == {"Sonarr 4K"}
    default = two.get("/api/v1/series/7/fansub-prefs").get_json()
    fourk = two.get("/api/v1/series/7/fansub-prefs?instance=Sonarr%204K").get_json()
    assert default["preferred_groups"] == [] and fourk["preferred_groups"] == ["A"]
    two.delete("/api/v1/series/7/fansub-prefs?instance=Sonarr%204K")
    assert db.session.query(FansubPreference).count() == 0


# ---- episodes -------------------------------------------------------------


def test_episode_history_asks_the_instance_client(two, monkeypatch):
    by_name = {"Sonarr 1": MagicMock(), "Sonarr 4K": MagicMock()}
    for m in by_name.values():
        m.get_episode_file_path.return_value = None
    seen = _clients(monkeypatch, by_name)
    two.get("/api/v1/episodes/5/history?instance=Sonarr%204K")
    two.get("/api/v1/episodes/5/history?instance=Nope")
    assert "Sonarr 4K" in seen
    by_name["Sonarr 4K"].get_episode_file_path.assert_called_once_with(5)


def test_series_override_patch_is_per_instance(two):
    two.patch("/api/v1/series/7/settings?instance=Sonarr%204K", json={"min_attempts_per_day": 9})
    default = two.get("/api/v1/series/7/settings").get_json()
    fourk = two.get("/api/v1/series/7/settings?instance=Sonarr%204K").get_json()
    assert default["min_attempts_per_day"] == 0
    assert fourk["min_attempts_per_day"] == 9
