"""Approval defers, rather than keeps, when the needed provider was not asked (#140)."""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import decision_log
from providers.base import ProviderRateLimitError
from services import mt_pending_approval

PAYLOAD = {"provider": "animetosho"}
ITEM = {"id": 7}


def _replace_that(monkeypatch, note, installed=False):
    def fake_replace(item, payload):
        note()
        return installed

    monkeypatch.setattr("services.mt_reseek._replace_original", fake_replace)
    monkeypatch.setattr("db.wanted.set_mt_pending_original", lambda *a: None)


@pytest.mark.parametrize(
    "note",
    [
        lambda: decision_log.provider_skipped("animetosho", "rate_limited"),
        lambda: decision_log.provider_skipped("animetosho", "budget_exhausted"),
        lambda: decision_log.provider_skipped("animetosho", "circuit_open"),
        lambda: decision_log.provider_failed("animetosho", "rate_limited"),
    ],
)
def test_a_temporarily_unavailable_provider_defers(monkeypatch, caplog, note):
    _replace_that(monkeypatch, note)

    with caplog.at_level(logging.INFO, logger="services.mt_pending_approval"):
        assert mt_pending_approval.approve_one(ITEM, PAYLOAD) == "deferred"

    assert "deferred" in caplog.text


@pytest.mark.parametrize(
    "note",
    [
        lambda: None,
        lambda: decision_log.provider_skipped("animetosho", "language_unsupported"),
        lambda: decision_log.provider_skipped("jimaku", "rate_limited"),
    ],
)
def test_a_genuine_miss_is_kept(monkeypatch, note):
    _replace_that(monkeypatch, note)

    assert mt_pending_approval.approve_one(ITEM, PAYLOAD) == "kept"


def test_an_install_wins_over_an_earlier_skip(monkeypatch):
    _replace_that(
        monkeypatch,
        lambda: decision_log.provider_skipped("animetosho", "rate_limited"),
        installed=True,
    )

    assert mt_pending_approval.approve_one(ITEM, PAYLOAD) == "installed"


@pytest.mark.parametrize("cause", ["circuit_open", "limiter", "server_429"])
def test_a_refused_download_defers(monkeypatch, cause):
    from providers import download_manager

    monkeypatch.setattr(
        download_manager, "_wait_for_rate_limit_slot", lambda *a: cause != "limiter"
    )
    provider = MagicMock()
    provider.download.side_effect = ProviderRateLimitError("429")
    breaker = MagicMock()
    breaker.allow_request.return_value = cause != "circuit_open"
    _replace_that(
        monkeypatch,
        lambda: download_manager.download_subtitle(
            {"animetosho": provider},
            {"animetosho": breaker},
            lambda name: True,
            SimpleNamespace(provider_name="animetosho", subtitle_id="1:2"),
        ),
    )

    assert mt_pending_approval.approve_one(ITEM, PAYLOAD) == "deferred"
