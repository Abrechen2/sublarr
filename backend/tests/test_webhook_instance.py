"""A webhook scans with the client of the instance that sent it (Forgejo #69).

Sonarr v4 names itself in the payload (``instanceName``); the webhook URL may also
carry ``?instance=``. Without either, or with a name that is not configured, the
default instance is used, as before.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from routes.webhooks import instance_for_webhook

_SONARR = [{"name": "Sonarr 1"}, {"name": "Sonarr 4K"}]
_RADARR = [{"name": "Radarr 1"}, {"name": "Radarr 4K"}]


@pytest.fixture(autouse=True)
def _two_instances():
    with (
        patch("config.get_sonarr_instances", return_value=_SONARR),
        patch("config.get_radarr_instances", return_value=_RADARR),
    ):
        yield


def test_the_payload_names_the_instance():
    assert instance_for_webhook("series", {"instanceName": "Sonarr 4K"}, None) == "Sonarr 4K"


def test_the_url_parameter_wins_over_the_payload():
    assert instance_for_webhook("series", {"instanceName": "Sonarr 4K"}, "Sonarr 1") == "Sonarr 1"


def test_an_unknown_name_is_the_default_instance():
    assert instance_for_webhook("series", {"instanceName": "Somebody else"}, None) is None
    assert instance_for_webhook("series", {}, "nope") is None


def test_radarr_names_are_checked_against_the_radarr_instances():
    assert instance_for_webhook("movie", {"instanceName": "Radarr 4K"}, None) == "Radarr 4K"
    assert instance_for_webhook("movie", {"instanceName": "Sonarr 4K"}, None) is None


def test_a_missing_payload_is_fine():
    assert instance_for_webhook("series", None, None) is None


@pytest.mark.parametrize("kind", ["sonarr", "radarr"])
def test_the_route_hands_the_instance_to_the_pipeline(app_ctx, tmp_path, monkeypatch, kind):
    from config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "media_path", str(tmp_path), raising=False)
    monkeypatch.setattr(settings, "webhook_secret", "s3cret", raising=False)
    video = tmp_path / "Ep.mkv"
    video.write_bytes(b"x")
    if kind == "sonarr":
        body = {
            "eventType": "Download",
            "instanceName": "Sonarr 4K",
            "series": {"id": 5, "title": "Show"},
            "episodeFile": {"path": str(video)},
        }
    else:
        body = {
            "eventType": "Download",
            "instanceName": "Radarr 4K",
            "movie": {"id": 5, "title": "Film"},
            "movieFile": {"path": str(video)},
        }
    with patch(f"routes.webhooks.{kind}._spawn_pipeline") as spawn:
        resp = app_ctx.test_client().post(
            f"/api/v1/webhook/{kind}", json=body, headers={"X-Api-Key": "s3cret"}
        )
    assert resp.status_code == 202
    assert spawn.call_args.kwargs["instance_name"] == body["instanceName"]


def test_the_pipeline_scans_with_that_instance(app_ctx):
    from routes.webhooks import _webhook_auto_pipeline

    class _S:
        webhook_delay_minutes = 0
        webhook_auto_scan = True
        webhook_auto_search = False
        webhook_auto_translate = False

    with (
        patch("routes.webhooks._arr_exclusion", return_value=None),
        patch("services.wanted_scanner.get_scanner") as get_scanner,
        patch("routes.webhooks.socketio"),
        patch("routes.webhooks.emit_event"),
    ):
        _webhook_auto_pipeline(
            "/m/Ep.mkv", "Show", 5, None, settings_snapshot=_S(), instance_name="Sonarr 4K"
        )
    get_scanner.return_value.scan_series.assert_called_once_with(5, instance_name="Sonarr 4K")


@pytest.mark.parametrize("kind", ["sonarr", "radarr"])
def test_an_unknown_instance_is_refused_with_two_instances(app_ctx, tmp_path, monkeypatch, kind):
    """A typo must not scan the first instance's same-numbered title (Codex review, finding 8)."""
    from config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "media_path", str(tmp_path), raising=False)
    monkeypatch.setattr(settings, "webhook_secret", "s3cret", raising=False)
    video = tmp_path / "Ep.mkv"
    video.write_bytes(b"x")
    body = {"eventType": "Download", "series": {"id": 5}, "episodeFile": {"path": str(video)}}
    if kind == "radarr":
        body = {"eventType": "Download", "movie": {"id": 5}, "movieFile": {"path": str(video)}}
    with patch(f"routes.webhooks.{kind}._spawn_pipeline") as spawn:
        resp = app_ctx.test_client().post(
            f"/api/v1/webhook/{kind}?instance=Sonarr-typo",
            json=body,
            headers={"X-Api-Key": "s3cret"},
        )
    assert resp.status_code == 400
    spawn.assert_not_called()


def test_with_one_instance_an_unknown_name_is_just_the_default():
    from routes.webhooks import resolve_webhook_instance

    with patch("config.get_sonarr_instances", return_value=[{"name": "Only"}]):
        assert resolve_webhook_instance("series", {}, "whatever") == (None, None)


def test_without_a_name_the_default_is_used_but_the_log_says_how_to_fix_it(caplog):
    from routes.webhooks import resolve_webhook_instance

    with caplog.at_level("WARNING"):
        assert resolve_webhook_instance("series", {}, None) == ("Sonarr 1", None)
    assert "?instance=" in caplog.text


def test_an_unnamed_webhook_is_the_pinned_owner_after_a_reorder(app_ctx):
    from routes.webhooks import resolve_webhook_instance
    from services import instance_scope

    instance_scope.forget_owner_cache()
    try:
        with patch("config.get_sonarr_instances", return_value=[{"name": "A"}, {"name": "B"}]):
            instance_scope.ensure_pinned()
        instance_scope.forget_owner_cache()
        with patch("config.get_sonarr_instances", return_value=[{"name": "B"}, {"name": "A"}]):
            assert resolve_webhook_instance("series", {}, None) == ("A", None)
    finally:
        instance_scope.forget_owner_cache()


def test_a_bad_url_name_is_refused_even_with_a_valid_payload_name():
    from routes.webhooks import resolve_webhook_instance

    instance, error = resolve_webhook_instance("series", {"instanceName": "Sonarr 1"}, "typo")
    assert instance is None
    assert "typo" in error


@pytest.mark.parametrize("kind", ["sonarr", "radarr"])
def test_an_unknown_instance_is_refused_before_anything_is_moved(
    app_ctx, tmp_path, monkeypatch, kind
):
    """Codex review: the quarantine ran before the instance was resolved and refused."""
    from config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "media_path", str(tmp_path), raising=False)
    monkeypatch.setattr(settings, "webhook_secret", "s3cret", raising=False)
    monkeypatch.setattr(settings, "upgrade_quarantine_sidecars", True, raising=False)
    video = tmp_path / "Ep.mkv"
    video.write_bytes(b"x")
    body = {
        "eventType": "Download",
        "isUpgrade": True,
        "series": {"id": 5},
        "episodeFile": {"path": str(video)},
    }
    if kind == "radarr":
        body = {
            "eventType": "Download",
            "isUpgrade": True,
            "movie": {"id": 5},
            "movieFile": {"path": str(video)},
        }
    with (
        patch(f"routes.webhooks.{kind}._spawn_pipeline"),
        patch("services.upgrade_sidecars.quarantine_for_upgrade") as quarantine,
    ):
        resp = app_ctx.test_client().post(
            f"/api/v1/webhook/{kind}?instance=typo", json=body, headers={"X-Api-Key": "s3cret"}
        )
    assert resp.status_code == 400
    quarantine.assert_not_called()
