"""Telemetry transparency: forbidden-field guard and last-sent payload record."""

import json
from unittest.mock import patch

from services import usage_stats


def _walk_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


class TestForbiddenFields:
    def test_builder_never_emits_a_forbidden_field(self, app_ctx):
        payload = usage_stats.build_usage_payload()
        leaked = set(_walk_keys(payload)) & usage_stats.FORBIDDEN_PAYLOAD_FIELDS
        assert not leaked

    def test_list_covers_the_documented_categories(self):
        f = usage_stats.FORBIDDEN_PAYLOAD_FIELDS
        for name in ("path", "title", "url", "api_key", "ip", "hostname"):
            assert name in f

    def test_find_forbidden_detects_nested_keys(self):
        bad = {"features": {"sonarr": {"url": "http://x"}}, "version": "1"}
        assert usage_stats.find_forbidden_fields(bad) == ["features.sonarr.url"]

    def test_find_forbidden_detects_url_and_ip_values(self):
        assert usage_stats.find_forbidden_fields({"a": "http://10.0.0.1:8989"})
        assert usage_stats.find_forbidden_fields({"a": "192.168.1.5"})
        assert not usage_stats.find_forbidden_fields({"a": "1.23.0", "b": ["x"]})

    def test_builder_drops_a_forbidden_group(self, app_ctx):
        with patch.object(usage_stats, "_features", return_value={"hostname": "box"}):
            payload = usage_stats.build_usage_payload()
        assert "features" not in payload


class TestLastPayload:
    def test_nothing_recorded_initially(self, app_ctx):
        assert usage_stats.get_last_sent() is None

    def test_tick_records_what_was_sent(self, app_ctx):
        usage_stats.set_consent("granted")
        with (
            patch.object(usage_stats, "get_stats_endpoint", return_value="https://t.example/ping"),
            patch.object(usage_stats, "send_ping", return_value=True),
        ):
            usage_stats.usage_stats_tick()
        last = usage_stats.get_last_sent()
        assert last["payload"]["install_id"] == usage_stats.get_or_create_install_id()
        assert last["sent_at"]

    def test_failed_ping_is_not_recorded(self, app_ctx):
        usage_stats.set_consent("granted")
        with (
            patch.object(usage_stats, "get_stats_endpoint", return_value="https://t.example/ping"),
            patch.object(usage_stats, "send_ping", return_value=False),
        ):
            usage_stats.usage_stats_tick()
        assert usage_stats.get_last_sent() is None

    def test_survives_restart_via_db(self, app_ctx):
        usage_stats.record_last_sent({"install_id": "abc", "version": "1"})
        usage_stats._last_sent_cache = None  # fresh process: DB is the source
        assert usage_stats.get_last_sent()["payload"] == {"install_id": "abc", "version": "1"}

    def test_withdrawing_consent_clears_the_record(self, app_ctx):
        usage_stats.record_last_sent({"install_id": "abc"})
        usage_stats.set_consent("denied")
        assert usage_stats.get_last_sent() is None


class TestLastPayloadRoute:
    def test_endpoint_returns_state_and_payload(self, client):
        with client.application.app_context():
            usage_stats.record_last_sent({"install_id": "abc", "version": "1"})
        body = client.get("/api/v1/usage-stats/last-payload").get_json()
        assert body["consent"] == "unset"
        assert body["install_id"]
        assert body["last_payload"] == {"install_id": "abc", "version": "1"}
        assert body["sent_at"]
        json.dumps(body)

    def test_endpoint_empty_when_nothing_sent(self, client):
        body = client.get("/api/v1/usage-stats/last-payload").get_json()
        assert body["last_payload"] is None
