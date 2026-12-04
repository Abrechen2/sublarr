"""The series health scan reads the episodes of the instance it names (Forgejo #69)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from services.subtitle_health.series_scan import _episode_targets, run_series_scan


def _clients():
    out = {}
    for name, ep_id in (("A", 100), ("B", 200)):
        c = MagicMock(name=name)
        c.get_episodes.return_value = [{"id": ep_id}]
        c.get_episode_file_path.return_value = None
        out[name] = c
    return out


def test_episode_targets_use_the_client_of_the_instance():
    clients = _clients()
    with patch(
        "services.subtitle_health.series_scan.get_sonarr_client",
        side_effect=lambda n=None: clients[n or "A"],
    ):
        assert [e for e, _ in _episode_targets(12, "B")] == [200]
        assert [e for e, _ in _episode_targets(12)] == [100]


def test_the_route_hands_the_instance_to_the_background_scan(client):
    with (
        patch("routes.tracks.submit_background", lambda fn: fn()),
        patch("routes.tracks.request_instance", return_value="B"),
        patch("services.subtitle_health.series_scan.run_series_scan", return_value={}) as run,
    ):
        resp = client.post("/api/v1/library/series/12/health/scan?instance=B")
    assert resp.status_code == 202
    run.assert_called_once_with(12, "B")


def test_run_series_scan_passes_the_instance_on():
    with patch(
        "services.subtitle_health.series_scan._episode_targets", return_value=[]
    ) as targets:
        run_series_scan(12, "B")
    targets.assert_called_once_with(12, "B")
