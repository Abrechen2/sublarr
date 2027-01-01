"""Sweep, health page and bulk sync ask every Sonarr/Radarr, not just the first."""

from unittest.mock import MagicMock, patch

import pytest

from services.subtitle_health import sweep, sweep_cursor


@pytest.fixture
def instances(app_ctx, monkeypatch):
    """Two Sonarr and two Radarr instances; "one" owns the default key."""
    from services import instance_scope

    entries = [
        {"name": "one", "url": "http://one.test", "api_key": "k"},
        {"name": "two", "url": "http://two.test", "api_key": "k"},
    ]
    monkeypatch.setattr("config.get_sonarr_instances", lambda: entries)
    monkeypatch.setattr("config.get_radarr_instances", lambda: entries)
    instance_scope.forget_owner_cache()
    yield entries
    instance_scope.forget_owner_cache()


def _sonarr(*episodes):
    client = MagicMock()
    client.list_series.return_value = [{"id": 1}]
    client.list_episodes.return_value = [{"id": e} for e in episodes]
    client.get_episode_file_path.side_effect = lambda e: f"/m/{e}.mkv"
    return client


def _tick(clients, **patches):
    seen = []

    def scan(ep_id, _path, _auto, instance=None):
        seen.append((instance, ep_id))
        return True

    with (
        patch.object(sweep, "get_sonarr_client", side_effect=lambda name=None: clients[name]),
        patch.object(sweep, "_sweep_episode", side_effect=scan),
        patch.object(sweep, "_sweep_enabled", return_value=True),
        patch.object(sweep, "_standalone_episodes", side_effect=lambda _after: iter(())),
        patch.multiple(sweep, **(patches or {"SWEEP_BUDGET_S": sweep.SWEEP_BUDGET_S})),
    ):
        sweep.subtitle_health_sweep_tick()
    return seen


def test_sweep_covers_both_instances_with_the_same_ids(instances):
    seen = _tick({"one": _sonarr(11, 12), "two": _sonarr(11)})
    assert seen == [("one", 11), ("one", 12), ("two", 11)]


def test_silent_instance_does_not_stop_the_other_and_keeps_its_resume_point(instances):
    down = MagicMock()
    down.list_series.return_value = None
    kept = (sweep.SOURCE_SONARR, 1, 11)
    sweep_cursor.save_cursor(kept)
    assert _tick({"one": down, "two": _sonarr(21)}) == [("two", 21)]
    assert sweep_cursor.load_cursor() == kept


def test_instance_that_fails_midway_does_not_stop_the_other(instances):
    failing = _sonarr(11)
    failing.list_episodes.return_value = None
    assert _tick({"one": failing, "two": _sonarr(21)}) == [("two", 21)]


def test_each_instance_resumes_where_it_stopped(instances):
    """A large first library must not use up every night."""
    clock = iter(range(0, 100_000))
    clients = {"one": _sonarr(*range(11, 40)), "two": _sonarr(*range(11, 40))}
    first = _tick(clients, _clock=lambda: next(clock), SWEEP_BUDGET_S=12)
    second = _tick(clients, _clock=lambda: next(clock), SWEEP_BUDGET_S=12)
    for name in ("one", "two"):
        nights = [[e for i, e in night if i == name] for night in (first, second)]
        assert nights[0] and nights[1]
        assert nights[1][0] == nights[0][-1] + 1


def test_health_names_the_instance_that_is_down(instances):
    from routes.system import health

    up, down = MagicMock(), MagicMock()
    up.health_check.return_value = (True, "OK")
    down.health_check.return_value = (False, "Cannot connect")
    for kind, check in (
        ("sonarr", health._health_check_sonarr),
        ("radarr", health._health_check_radarr),
    ):
        target = f"{kind}_client.get_{kind}_client"
        with patch(target, side_effect=lambda name=None: {"one": up, "two": down}.get(name, up)):
            assert check()[0] == {kind: "unhealthy: two: Cannot connect"}
        with patch(target, return_value=up):
            assert check()[0] == {kind: "OK"}


def test_bulk_sync_collects_every_library(instances):
    from routes import video_sync

    def sonarr(name=None):
        client = MagicMock()
        client.get_series.return_value = [{"id": 1}]
        client.get_episode_files_by_series.return_value = {1: {"path": f"/tv/{name}.mkv"}}
        return client

    def radarr(name=None):
        client = MagicMock()
        client.get_movies.return_value = [
            {"hasFile": True, "movieFile": {"path": f"/film/{name}.mkv"}}
        ]
        return client

    with (
        patch("sonarr_client.get_sonarr_client", side_effect=sonarr),
        patch("radarr_client.get_radarr_client", side_effect=radarr),
    ):
        assert video_sync._bulk_videos_from_sonarr(None) == ["/tv/one.mkv", "/tv/two.mkv"]
        assert video_sync._bulk_videos_from_sonarr(None, "two") == ["/tv/two.mkv"]
        assert video_sync._bulk_videos_from_radarr() == ["/film/one.mkv", "/film/two.mkv"]
