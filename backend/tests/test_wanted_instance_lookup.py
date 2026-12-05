"""Per-title wanted lookups never mix the rows of two instances (Forgejo #69)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from db.wanted import find_wanted_by_episode, upsert_wanted_item

_SONARR = [
    {"name": "Sonarr 1", "url": "http://s1:8989", "api_key": "k"},
    {"name": "Sonarr 4K", "url": "http://s2:8989", "api_key": "k"},
]
_RADARR = [
    {"name": "R1", "url": "http://r1", "api_key": "k"},
    {"name": "R2", "url": "http://r2", "api_key": "k"},
]


@pytest.fixture
def two_wanted(app_ctx, tmp_path):
    with (
        patch("config.get_sonarr_instances", return_value=_SONARR),
        patch("config.get_radarr_instances", return_value=_RADARR),
    ):
        ids = {}
        for name in ("Sonarr 4K", "Sonarr 1"):
            ids[name], _ = upsert_wanted_item(
                "episode",
                str(tmp_path / f"{name}.mkv"),
                title=name,
                sonarr_series_id=12,
                sonarr_episode_id=99,
                target_language="de",
                instance_name=name,
            )
        with app_ctx.test_client() as client:
            yield client, ids


def test_episode_lookup_without_instance_is_the_default_instance(two_wanted):
    _, ids = two_wanted
    # B was written first: an unfiltered query would pick it for the default instance
    assert find_wanted_by_episode(99, "de")["id"] == ids["Sonarr 1"]
    assert find_wanted_by_episode(99, "de", "Sonarr 4K")["id"] == ids["Sonarr 4K"]


def test_wanted_list_of_a_series_is_filtered_by_instance(two_wanted):
    client, ids = two_wanted
    own = client.get("/api/v1/wanted?series_id=12&instance=Sonarr 4K").get_json()
    default = client.get("/api/v1/wanted?series_id=12").get_json()
    assert [i["id"] for i in own["data"]] == [ids["Sonarr 4K"]]
    assert [i["id"] for i in default["data"]] == [ids["Sonarr 1"]]


def test_unscoped_wanted_list_still_shows_every_instance(two_wanted):
    client, ids = two_wanted
    everything = client.get("/api/v1/wanted").get_json()
    assert {i["id"] for i in everything["data"]} == set(ids.values())


def test_batch_search_of_a_series_searches_one_instance(two_wanted):
    client, ids = two_wanted
    with (
        patch("wanted_search.process_wanted_batch", return_value=iter(())) as batch,
        patch("routes.wanted.search.submit_background", lambda fn: fn()),
    ):
        resp = client.post(
            "/api/v1/wanted/batch-search",
            json={"series_ids": [12], "instance": "Sonarr 4K"},
        )
    assert resp.status_code == 202
    assert batch.call_args[0][0] == [ids["Sonarr 4K"]]
    assert resp.get_json()["total_items"] == 1


def test_movie_detail_follows_the_radarr_instance(two_wanted, tmp_path):
    from unittest.mock import MagicMock

    from db.repositories.profiles import ProfileRepository

    client, _ = two_wanted
    repo = ProfileRepository()
    german = repo.create_profile("german", "en", "English", ["de"], ["German"])
    french = repo.create_profile("french", "en", "English", ["fr"], ["French"])
    repo.set_movie_profile(7, german, "R1")
    repo.set_movie_profile(7, french, "R2")
    for name in ("R1", "R2"):
        upsert_wanted_item(
            "movie",
            str(tmp_path / f"{name}.mkv"),
            title=name,
            radarr_movie_id=7,
            target_language="de",
            instance_name=name,
        )
    upsert_wanted_item(
        "movie",
        str(tmp_path / "R2b.mkv"),
        radarr_movie_id=7,
        target_language="fr",
        instance_name="R2",
    )
    clients = {}
    for name in ("R1", "R2"):
        rc = MagicMock(name=name)
        rc.get_movie_by_id.return_value = {"id": 7, "title": name, "images": []}
        clients[name] = rc
    with (
        patch("radarr_client.get_radarr_client", side_effect=lambda n=None: clients[n or "R1"]),
        patch("services.media_ids._radarr_configured", return_value=True),
        patch("services.movie_video_path.radarr_movie_video_path", return_value=None),
    ):
        own = client.get("/api/v1/standalone/movies/7?instance=R2").get_json()
        default = client.get("/api/v1/standalone/movies/7").get_json()
    assert (own["title"], own["profile_name"], own["wanted_count"]) == ("R2", "french", 2)
    assert (default["title"], default["profile_name"], default["wanted_count"]) == (
        "R1",
        "german",
        1,
    )


def test_rows_of_a_removed_instance_stay_out_of_a_series_lookup(two_wanted):
    client, ids = two_wanted
    from services.instance_scope import ensure_pinned

    ensure_pinned()  # start-up with both instances: the install is marked as "had several"
    with patch("config.get_sonarr_instances", return_value=_SONARR[:1]):
        listed = client.get("/api/v1/wanted?series_id=12").get_json()
        from db.wanted import get_wanted_for_series

        rows = get_wanted_for_series(12)
    assert [i["id"] for i in listed["data"]] == [ids["Sonarr 1"]]
    assert [r["id"] for r in rows] == [ids["Sonarr 1"]]


def test_radarr_movie_filter_is_not_the_standalone_filter(two_wanted, tmp_path):
    client, _ = two_wanted
    ids = {}
    for name in ("R1", "R2"):
        ids[name], _ = upsert_wanted_item(
            "movie",
            str(tmp_path / f"{name}.mkv"),
            title=name,
            radarr_movie_id=12,
            target_language="de",
            instance_name=name,
        )
    standalone, _ = upsert_wanted_item(
        "movie",
        str(tmp_path / "solo.mkv"),
        title="solo",
        standalone_movie_id=12,
        target_language="de",
    )
    own = client.get("/api/v1/wanted?radarr_movie_id=12&instance=R2").get_json()
    default = client.get("/api/v1/wanted?radarr_movie_id=12").get_json()
    solo = client.get("/api/v1/wanted?movie_id=-12").get_json()
    assert [i["id"] for i in own["data"]] == [ids["R2"]]
    assert [i["id"] for i in default["data"]] == [ids["R1"]]
    assert [i["id"] for i in solo["data"]] == [standalone]
