"""A short-window 429 parks the provider briefly, a quota-style one keeps the full throttle."""

from types import SimpleNamespace

import pytest

from providers.base import ProviderRateLimitError
from providers.search_coordinator import SearchCoordinatorMixin


def _handle(monkeypatch, error, throttle_min=60):
    calls = []
    monkeypatch.setattr(
        "db.providers.auto_disable_provider",
        lambda name, cooldown_minutes=30: calls.append((name, cooldown_minutes)),
    )
    coordinator = SearchCoordinatorMixin.__new__(SearchCoordinatorMixin)
    coordinator.settings = SimpleNamespace(
        provider_rate_limit_throttle_minutes=throttle_min, provider_budget_enabled=False
    )
    coordinator._providers = {}
    coordinator._handle_rate_limit_exception(error, "animetosho", None, {})
    return calls


def test_a_burst_limit_parks_the_provider_for_ten_minutes(monkeypatch):
    calls = _handle(monkeypatch, ProviderRateLimitError("slow down", retry_after=60))

    assert calls == [("animetosho", 10)]


def test_a_daily_quota_keeps_the_configured_throttle(monkeypatch):
    from datetime import UTC, datetime, timedelta

    err = ProviderRateLimitError(
        "quota", retry_after=60, reset_at=datetime.now(UTC) + timedelta(hours=5)
    )

    assert _handle(monkeypatch, err) == [("animetosho", 60)]


def test_a_long_retry_after_keeps_the_configured_throttle(monkeypatch):
    assert _handle(monkeypatch, ProviderRateLimitError("later", retry_after=3600)) == [
        ("animetosho", 60)
    ]


@pytest.mark.parametrize("configured", [5, 10])
def test_the_short_cooldown_never_exceeds_the_setting(monkeypatch, configured):
    calls = _handle(monkeypatch, ProviderRateLimitError("x", retry_after=30), configured)

    assert calls == [("animetosho", configured)]
