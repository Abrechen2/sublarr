"""Tests for ProviderBudgetManager integration into SearchCoordinator.search().

Covers the budget-gate block added to providers/search_coordinator.py:
- Exhausted budget -> provider skipped silently, no consume().
- Allowed budget -> consume() called once, provider.search() called once.
- Gate disabled via provider_budget_enabled -> check() never invoked.
- Tier lookup resolves the correct rate_limits[tier] dict.
"""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest

from providers.base import ProviderRateLimitError, SubtitleFormat, SubtitleResult, VideoQuery
from services.provider_budget import BudgetDecision, ProviderBudgetManager


def _make_result(provider_name: str = "test_provider") -> SubtitleResult:
    return SubtitleResult(
        provider_name=provider_name,
        subtitle_id="sub-001",
        language="de",
        format=SubtitleFormat.SRT,
        filename="test.srt",
        score=80,
        release_info="",
        hearing_impaired=False,
        forced=False,
        provider_data={},
    )


def _make_provider(
    name: str = "test_provider",
    tier: str = "free",
    rate_limits=None,
    config_fields=None,
):
    """Build a lightweight fake provider with gate metadata on its class.

    The gate reads ``type(provider).rate_limits`` / ``type(provider).config_fields``
    so a real class with ClassVars is required (a bare ``MagicMock`` would be read
    via ``type(mock)`` and return a MagicMock, not declarative provider metadata).
    """
    _rate_limits = rate_limits or {"free": {"second": 5, "hour": 200, "day": 1000}}
    _config_fields = config_fields
    if _config_fields is None:
        _config_fields = [
            {
                "key": f"{name}_api_key",
                "label": "API Key",
                "type": "password",
                "required": True,
            }
        ]
    _result = _make_result(name)

    class _FakeProvider:
        rate_limits = _rate_limits
        config_fields = _config_fields

        def __init__(self):
            self.name = name
            self.tier = tier
            # Avoid _search_provider_with_retry's "session is None" short-circuit.
            self.session = object()
            self.search = MagicMock(return_value=[_result])
            self.download = MagicMock(return_value=b"")

    return _FakeProvider()


def _patch_db_noop(monkeypatch):
    monkeypatch.setattr("db.providers.is_provider_auto_disabled", lambda name: False)
    monkeypatch.setattr("db.providers.update_provider_stats", lambda *a, **kw: None)
    monkeypatch.setattr("db.providers.cache_provider_results", lambda *a, **kw: None)
    monkeypatch.setattr("db.providers.get_cached_results", lambda *a, **kw: None)
    monkeypatch.setattr("db.providers.get_all_provider_stats", lambda: [], raising=False)
    monkeypatch.setattr("db.blacklist.is_blacklisted", lambda *a, **kw: False)


def _bypass_fast_cache(monkeypatch):
    monkeypatch.setattr("providers.ProviderManager._get_cache_backend", staticmethod(lambda: None))


def _make_query() -> VideoQuery:
    return VideoQuery(file_path="/test/movie.mkv", languages=["de"], forced_only=False)


@pytest.fixture
def budget_exhausted():
    m = MagicMock(spec=ProviderBudgetManager)
    m.check.return_value = BudgetDecision(allow=False, wait_seconds=3600, reason="day limit")
    return m


@pytest.fixture
def budget_allows():
    m = MagicMock(spec=ProviderBudgetManager)
    m.check.return_value = BudgetDecision(allow=True)
    return m


def _build_manager(monkeypatch, provider):
    from providers import ProviderManager

    _patch_db_noop(monkeypatch)
    _bypass_fast_cache(monkeypatch)

    manager = ProviderManager()
    manager._providers.clear()
    manager._providers[provider.name] = provider

    cb = MagicMock()
    cb.allow_request.return_value = True
    manager._circuit_breakers[provider.name] = cb

    return manager


class TestBudgetGate:
    """Integration tests around SearchCoordinatorMixin.search() budget gate."""

    def test_exhausted_budget_skips_provider_silently(self, app_ctx, monkeypatch, budget_exhausted):
        provider = _make_provider("test_provider")
        manager = _build_manager(monkeypatch, provider)
        # provider_budget_enabled is True by default — don't touch settings here.
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_exhausted
        )

        manager.search(_make_query())

        provider.search.assert_not_called()
        budget_exhausted.consume.assert_not_called()

    def test_allowed_budget_consumes_and_searches(self, app_ctx, monkeypatch, budget_allows):
        provider = _make_provider("test_provider")
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        # Phase 4a: KeySelector is now in the gate path — feed a stub key.
        ks_mock = MagicMock()
        ks_mock.pick.return_value = {
            "id": 1,
            "api_key": "x",
            "username": None,
            "password": None,
        }
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)

        manager.search(_make_query())

        provider.search.assert_called_once()
        budget_allows.consume.assert_called_once_with("test_provider", key_id=1)

    def test_gate_disabled_via_settings_bypasses_budget(self, app_ctx, monkeypatch):
        provider = _make_provider("test_provider")
        manager = _build_manager(monkeypatch, provider)

        # Disable the gate on this manager's settings
        manager.settings = manager.settings.model_copy(update={"provider_budget_enabled": False})

        sentinel_budget = MagicMock(spec=ProviderBudgetManager)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: sentinel_budget
        )

        manager.search(_make_query())

        sentinel_budget.check.assert_not_called()
        sentinel_budget.consume.assert_not_called()
        provider.search.assert_called_once()

    def test_tier_lookup_passes_correct_rate_limits(self, app_ctx, monkeypatch, budget_allows):
        vip_limits = {
            "free": {"second": 5, "hour": 200, "day": 1000},
            "vip": {"second": 10, "hour": 1000, "day": 10000},
        }
        provider = _make_provider("vip_provider", tier="vip", rate_limits=vip_limits)
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )

        manager.search(_make_query())

        budget_allows.check.assert_called_once()
        args, kwargs = budget_allows.check.call_args
        # check(name, limits_dict) — argument order depends on implementation
        # Accept positional or keyword
        passed_limits = args[1] if len(args) > 1 else kwargs.get("limits")
        passed_name = args[0] if args else kwargs.get("provider") or kwargs.get("name")
        assert passed_name == "vip_provider"
        assert passed_limits == vip_limits["vip"]
        assert passed_limits["day"] == 10000


class TestRecord429Hook:
    """Phase 3: record_429 is called on ProviderRateLimitError."""

    def test_rate_limit_calls_record_429_with_day_window_by_default(
        self, app_ctx, monkeypatch, budget_allows
    ):
        """retry_after > 120 → window=DAY, limit from rate_limits['free']['day']."""
        provider = _make_provider("opensubtitles")
        provider.search.side_effect = ProviderRateLimitError("rate limited", retry_after=3600)
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        # Phase 4a: KeySelector is now in the gate path — feed a stub key.
        ks_mock = MagicMock()
        ks_mock.pick.return_value = {
            "id": 1,
            "api_key": "x",
            "username": None,
            "password": None,
        }
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        # Prevent the existing throttle persistence (auto_disable_provider) from
        # touching the DB during this test.
        monkeypatch.setattr(
            "db.providers.auto_disable_provider", lambda *a, **kw: None, raising=False
        )

        manager.search(_make_query())

        budget_allows.record_429.assert_called_once()
        args, kwargs = budget_allows.record_429.call_args
        from services.provider_budget import BudgetWindow

        # Positional: (provider_name,)
        assert args[0] == "opensubtitles"
        assert kwargs["window"] == BudgetWindow.DAY
        assert kwargs["configured_limit"] == 1000  # rate_limits["free"]["day"] from _make_provider

    def test_short_retry_after_classifies_as_second_window(
        self, app_ctx, monkeypatch, budget_allows
    ):
        """retry_after <= 120 → window=SECOND, limit from rate_limits['free']['second']."""
        provider = _make_provider("opensubtitles")
        provider.search.side_effect = ProviderRateLimitError("too fast", retry_after=60)
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        # Phase 4a: KeySelector is now in the gate path — feed a stub key.
        ks_mock = MagicMock()
        ks_mock.pick.return_value = {
            "id": 1,
            "api_key": "x",
            "username": None,
            "password": None,
        }
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        monkeypatch.setattr(
            "db.providers.auto_disable_provider", lambda *a, **kw: None, raising=False
        )

        manager.search(_make_query())

        budget_allows.record_429.assert_called_once()
        kwargs = budget_allows.record_429.call_args.kwargs
        from services.provider_budget import BudgetWindow

        assert kwargs["window"] == BudgetWindow.SECOND
        assert kwargs["configured_limit"] == 5  # rate_limits["free"]["second"]

    def test_budget_disabled_skips_record_429(self, app_ctx, monkeypatch, budget_allows):
        """When provider_budget_enabled=False, record_429 must not fire."""
        provider = _make_provider("opensubtitles")
        provider.search.side_effect = ProviderRateLimitError("rate limited", retry_after=3600)
        manager = _build_manager(monkeypatch, provider)
        manager.settings = manager.settings.model_copy(update={"provider_budget_enabled": False})
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        monkeypatch.setattr(
            "db.providers.auto_disable_provider", lambda *a, **kw: None, raising=False
        )

        manager.search(_make_query())

        budget_allows.record_429.assert_not_called()

    def test_missing_window_limit_skips_record_429(self, app_ctx, monkeypatch, budget_allows):
        """When rate_limits[tier] has no matching window, record_429 must not fire."""
        # vip tier has "day" but no "second"; retry_after=60 classifies as SECOND.
        vip_limits = {"vip": {"day": 500}}
        provider = _make_provider("vip_provider", tier="vip", rate_limits=vip_limits)
        provider.search.side_effect = ProviderRateLimitError("too fast", retry_after=60)
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        monkeypatch.setattr(
            "db.providers.auto_disable_provider", lambda *a, **kw: None, raising=False
        )

        manager.search(_make_query())

        budget_allows.record_429.assert_not_called()


class TestKeySelectorIntegration:
    """Phase 4a: SearchCoordinator routes each call through KeySelector."""

    def test_keyless_provider_without_pool_rows_searches_anonymously(
        self, app_ctx, monkeypatch, budget_allows, caplog
    ):
        provider = _make_provider("gestdown", config_fields=[])
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        ks_mock = MagicMock()
        ks_mock.pick.return_value = None
        ks_mock.has_pool_rows.return_value = False
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        skipped = MagicMock()
        monkeypatch.setattr("providers.search_coordinator.decision_log.provider_skipped", skipped)
        caplog.set_level(logging.WARNING, logger="providers.search_coordinator")

        results = manager.search(_make_query())

        provider.search.assert_called_once()
        assert [result.provider_name for result in results] == ["gestdown"]
        budget_allows.consume.assert_called_once_with("gestdown", key_id=None)
        skipped.assert_not_called()
        assert "no usable key in pool" not in caplog.text

    def test_credentialed_provider_without_pool_rows_is_still_skipped(
        self, app_ctx, monkeypatch, budget_allows, caplog
    ):
        provider = _make_provider("opensubtitles")
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        ks_mock = MagicMock()
        ks_mock.pick.return_value = None
        ks_mock.has_pool_rows.return_value = False
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        skipped = MagicMock()
        monkeypatch.setattr("providers.search_coordinator.decision_log.provider_skipped", skipped)
        caplog.set_level(logging.WARNING, logger="providers.search_coordinator")

        manager.search(_make_query())

        provider.search.assert_not_called()
        budget_allows.consume.assert_not_called()
        skipped.assert_called_once_with("opensubtitles", "no_pool_key")
        assert "opensubtitles: no usable key in pool" in caplog.text

    def test_keyless_provider_with_unusable_pool_rows_is_still_skipped(
        self, app_ctx, monkeypatch, budget_allows, caplog
    ):
        provider = _make_provider("gestdown", config_fields=[])
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        ks_mock = MagicMock()
        ks_mock.pick.return_value = None
        ks_mock.has_pool_rows.return_value = True
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        skipped = MagicMock()
        monkeypatch.setattr("providers.search_coordinator.decision_log.provider_skipped", skipped)
        caplog.set_level(logging.WARNING, logger="providers.search_coordinator")

        manager.search(_make_query())

        provider.search.assert_not_called()
        budget_allows.consume.assert_not_called()
        # Rows exist, all unusable: "not now", which a search must not book as a miss.
        skipped.assert_called_once_with("gestdown", "pool_cooling")
        assert "gestdown: no usable key in pool" in caplog.text

    def test_allowed_budget_consumes_with_key_id(self, app_ctx, monkeypatch, budget_allows):
        provider = _make_provider("opensubtitles")
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        ks_mock = MagicMock()
        ks_mock.pick.return_value = {
            "id": 42,
            "api_key": "k",
            "username": None,
            "password": None,
        }
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)

        manager.search(_make_query())

        # consume must be called with key_id=42 (kwarg)
        budget_allows.consume.assert_called_once()
        args, kwargs = budget_allows.consume.call_args
        assert args[0] == "opensubtitles"
        assert kwargs.get("key_id") == 42

    def test_selector_returns_none_skips_provider(self, app_ctx, monkeypatch, budget_allows):
        provider = _make_provider("opensubtitles")
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        ks_mock = MagicMock()
        ks_mock.pick.return_value = None
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)

        manager.search(_make_query())

        provider.search.assert_not_called()
        budget_allows.consume.assert_not_called()

    def test_selector_result_injects_credentials_on_provider(
        self, app_ctx, monkeypatch, budget_allows
    ):
        provider = _make_provider("opensubtitles")
        # Capture credentials at the moment search is invoked, since the
        # coordinator restores the previous values after the call returns.
        captured: dict = {}

        def capturing_search(_q):
            captured["api_key"] = provider.api_key
            captured["username"] = provider.username
            captured["password"] = provider.password
            return []

        provider.search = MagicMock(side_effect=capturing_search, return_value=[])

        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(
            "providers.search_coordinator.get_budget_manager", lambda: budget_allows
        )
        ks_mock = MagicMock()
        ks_mock.pick.return_value = {
            "id": 7,
            "api_key": "my-key",
            "username": "user",
            "password": "pw",
        }
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)

        manager.search(_make_query())

        # Credentials must be visible INSIDE provider.search() — they are
        # restored to their previous values afterwards.
        assert captured["api_key"] == "my-key"
        assert captured["username"] == "user"
        assert captured["password"] == "pw"

    def test_budget_gate_unchanged_when_budget_enabled_is_false(
        self, app_ctx, monkeypatch, budget_allows
    ):
        """Disabling provider_budget_enabled bypasses KeySelector too —
        legacy path still works without pool rows."""
        provider = _make_provider("opensubtitles")
        manager = _build_manager(monkeypatch, provider)
        manager.settings = manager.settings.model_copy(update={"provider_budget_enabled": False})
        ks_mock = MagicMock()
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        manager.search(_make_query())

        ks_mock.pick.assert_not_called()
        provider.search.assert_called_once()


class TestConfiguredKeyWithoutPoolRow:
    """GH #207: a key saved in Settings must reach the search.

    The documented path (Settings -> Providers -> SubSource -> API Key) writes
    ``subsource_api_key`` to config. The pool was seeded from config exactly
    once (migration p4a, April 2026) for five providers; SubSource arrived
    later and never got a row, and the Settings pool editor lists only those
    five. So a correct key passed the connectivity test, initialised the
    provider — and every real search was gated out as "no usable key in pool".
    """

    @staticmethod
    def _run(monkeypatch, *, key_value, pool_rows_exist, budget):
        provider = _make_provider("subsource")
        manager = _build_manager(monkeypatch, provider)
        monkeypatch.setattr(manager.settings, "subsource_api_key", key_value, raising=False)
        monkeypatch.setattr("providers.search_coordinator.get_budget_manager", lambda: budget)
        ks_mock = MagicMock()
        ks_mock.pick.return_value = None
        ks_mock.has_pool_rows.return_value = pool_rows_exist
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        skipped = MagicMock()
        monkeypatch.setattr("providers.search_coordinator.decision_log.provider_skipped", skipped)
        manager.search(_make_query())
        return provider, skipped

    def test_a_key_in_settings_searches_without_a_pool_row(
        self, app_ctx, monkeypatch, budget_allows
    ):
        provider, skipped = self._run(
            monkeypatch, key_value="live-key", pool_rows_exist=False, budget=budget_allows
        )
        provider.search.assert_called_once()
        budget_allows.consume.assert_called_once_with("subsource", key_id=None)
        skipped.assert_not_called()

    def test_no_key_anywhere_is_still_skipped(self, app_ctx, monkeypatch, budget_allows):
        provider, skipped = self._run(
            monkeypatch, key_value="  ", pool_rows_exist=False, budget=budget_allows
        )
        provider.search.assert_not_called()
        skipped.assert_called_once_with("subsource", "no_pool_key")

    def test_exhausted_pool_rows_are_not_bypassed_by_the_settings_key(
        self, app_ctx, monkeypatch, budget_allows
    ):
        """Rows exist but none is usable (429-cooling, exhausted): the pool's
        throttling decision stands; the Settings key is no way around it."""
        provider, skipped = self._run(
            monkeypatch, key_value="live-key", pool_rows_exist=True, budget=budget_allows
        )
        provider.search.assert_not_called()
        skipped.assert_called_once_with("subsource", "pool_cooling")


class TestSecondWindowWait:
    """A spent per-second window clears in under a second — wait, do not skip.

    Prod 2026-12-10: concurrent searches skipped AnimeTosho (the only DE ASS
    source) with "second limit reached (1/1)", only OpenSubtitles answered and
    the miss was booked as a real failed attempt.
    """

    def _wire(self, monkeypatch, decisions):
        provider = _make_provider("test_provider")
        manager = _build_manager(monkeypatch, provider)
        budget = MagicMock(spec=ProviderBudgetManager)
        budget.check.side_effect = decisions
        monkeypatch.setattr("providers.search_coordinator.get_budget_manager", lambda: budget)
        ks_mock = MagicMock()
        ks_mock.pick.return_value = {"id": 1, "api_key": "x", "username": None, "password": None}
        monkeypatch.setattr("providers.search_coordinator.get_key_selector", lambda: ks_mock)
        slept: list[float] = []
        monkeypatch.setattr("providers.search_coordinator.time.sleep", slept.append)
        return provider, manager, slept

    def test_second_window_is_waited_out_not_skipped(self, app_ctx, monkeypatch):
        provider, manager, slept = self._wire(
            monkeypatch,
            [
                BudgetDecision(allow=False, wait_seconds=1, reason="second limit reached (3/3)"),
                BudgetDecision(allow=True),
            ],
        )

        manager.search(_make_query())

        provider.search.assert_called_once()
        assert slept == [1]

    def test_hour_window_is_still_skipped_without_waiting(self, app_ctx, monkeypatch):
        provider, manager, slept = self._wire(
            monkeypatch,
            [BudgetDecision(allow=False, wait_seconds=1800, reason="hour limit reached (9/9)")],
        )

        manager.search(_make_query())

        provider.search.assert_not_called()
        assert slept == []
