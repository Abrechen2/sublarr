"""Foreign-track cleanup protections follow the title's own instance (Forgejo #69)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from db.models.core import SeriesSettings
from extensions import db

_TWO = [{"name": "Sonarr 1"}, {"name": "Sonarr 4K"}]


def _now():
    return datetime.now(UTC)


@pytest.fixture
def two_instances(app_ctx):
    from services import instance_scope

    instance_scope.forget_owner_cache()
    with (
        patch("config.get_sonarr_instances", return_value=_TWO),
        patch("config.get_radarr_instances", return_value=[{"name": "R1"}, {"name": "R2"}]),
    ):
        yield app_ctx
    instance_scope.forget_owner_cache()


def _settings(instance_name, series_id, **fields):
    db.session.add(
        SeriesSettings(
            instance_name=instance_name, sonarr_series_id=series_id, updated_at=_now(), **fields
        )
    )
    db.session.commit()


def test_per_item_switch_reads_the_items_own_instance(two_instances):
    from services.foreign_track_cleanup import foreign_track_cleanup_decision

    _settings("", 12, cleanup_foreign_tracks=True)
    _settings("Sonarr 4K", 12, cleanup_foreign_tracks=False)
    with patch("config.get_settings", return_value=MagicMock(cleanup_foreign_tracks_default=True)):
        a = {"sonarr_series_id": 12, "instance_name": "Sonarr 1"}
        b = {"sonarr_series_id": 12, "instance_name": "Sonarr 4K"}
        assert foreign_track_cleanup_decision(a) is True
        assert foreign_track_cleanup_decision(b) is False


def test_resolve_policy_reads_the_instances_own_override(two_instances):
    from services.foreign_tracks.policy import resolve_policy

    _settings("", 12, cleanup_keep_sdh=False)
    _settings("Sonarr 4K", 12, cleanup_keep_sdh=True)
    assert resolve_policy(series_id=12).keep_sdh is False
    assert resolve_policy(series_id=12, instance_name="Sonarr 4K").keep_sdh is True


def test_sweep_excludes_the_second_instances_series(two_instances):
    """B/12 is switched off with the global switch on: B's folder must be protected,
    asked from B's own client, not the default one."""
    from services.foreign_tracks.policy import override_paths

    _settings("Sonarr 4K", 12, cleanup_foreign_tracks=False)
    clients = {}

    def client_for(name=None):
        c = MagicMock()
        c.health_check.return_value = (True, "")
        c.lookup_series.return_value = (200, {"path": f"/tv/{name or 'default'}/Show"})
        clients[name] = c
        return c

    with (
        patch("sonarr_client.get_sonarr_client", side_effect=client_for),
        patch("radarr_client.get_radarr_client", return_value=None),
        patch("config_utils.map_path", side_effect=lambda p: p),
    ):
        result = override_paths()
    assert result.complete is True
    assert result.excluded == ["/tv/Sonarr 4K/Show"]
    assert None not in clients  # the default client never answered for B's row
