"""Tests for min_attempts_per_day prefix (Phase 4a)."""

from __future__ import annotations

from unittest.mock import patch

from services.wanted_search_runner import _collect_min_attempts_items


def test_prefix_returns_oldest_searched_per_series():
    candidates = {
        ("", 100): [
            {"id": 1, "sonarr_series_id": 100, "last_search_at": None},
            {"id": 2, "sonarr_series_id": 100, "last_search_at": "2026-04-17T10:00:00+00:00"},
            {"id": 3, "sonarr_series_id": 100, "last_search_at": "2026-04-17T11:00:00+00:00"},
        ]
    }
    with (
        patch(
            "services.wanted_search_runner._series_min_attempts_config",
            return_value={("", 100): 2},
        ),
        patch(
            "services.wanted_search_runner._series_searches_today",
            return_value={("", 100): 0},
        ),
        patch(
            "services.wanted_search_runner._wanted_items_by_series",
            return_value=candidates,
        ),
    ):
        out = _collect_min_attempts_items()
    assert [i["id"] for i in out] == [1, 2]


def test_prefix_clamped_when_fewer_items_than_min():
    candidates = {("", 100): [{"id": 1, "sonarr_series_id": 100, "last_search_at": None}]}
    with (
        patch(
            "services.wanted_search_runner._series_min_attempts_config",
            return_value={("", 100): 5},
        ),
        patch(
            "services.wanted_search_runner._series_searches_today",
            return_value={("", 100): 0},
        ),
        patch(
            "services.wanted_search_runner._wanted_items_by_series",
            return_value=candidates,
        ),
    ):
        out = _collect_min_attempts_items()
    assert len(out) == 1


def test_prefix_subtracts_already_searched_today():
    candidates = {
        ("", 100): [
            {"id": 1, "sonarr_series_id": 100, "last_search_at": None},
            {"id": 2, "sonarr_series_id": 100, "last_search_at": None},
        ]
    }
    with (
        patch(
            "services.wanted_search_runner._series_min_attempts_config",
            return_value={("", 100): 3},
        ),
        patch(
            "services.wanted_search_runner._series_searches_today",
            return_value={("", 100): 2},
        ),
        patch(
            "services.wanted_search_runner._wanted_items_by_series",
            return_value=candidates,
        ),
    ):
        out = _collect_min_attempts_items()
    assert len(out) == 1


def test_empty_when_no_series_have_min_configured():
    with patch(
        "services.wanted_search_runner._series_min_attempts_config",
        return_value={},
    ):
        assert _collect_min_attempts_items() == []


# --- two instances share a series id (Forgejo #69) ---------------------------


def _two_instances_with_items():
    from datetime import UTC, datetime
    from unittest.mock import patch as _patch

    from db.models.core import SeriesSettings, WantedItem
    from extensions import db

    now = datetime.now(UTC)
    db.session.add(
        SeriesSettings(
            instance_name="Sonarr 4K", sonarr_series_id=12, min_attempts_per_day=2, updated_at=now
        )
    )
    for n, (inst, searched) in enumerate(
        [("Sonarr 1", True), ("Sonarr 1", True), ("Sonarr 4K", False), ("Sonarr 4K", False)]
    ):
        db.session.add(
            WantedItem(
                item_type="episode",
                sonarr_series_id=12,
                instance_name=inst,
                file_path=f"/tv/{inst}/{n}.mkv",
                status="wanted",
                added_at=now,
                updated_at=now,
                last_search_at=now if searched else None,
            )
        )
    db.session.commit()
    return (
        _patch(
            "config.get_sonarr_instances",
            return_value=[{"name": "Sonarr 1"}, {"name": "Sonarr 4K"}],
        ),
    )


def test_second_instances_override_applies_to_its_own_series(app_ctx):
    from services import instance_scope
    from services.wanted_search_runner import _collect_min_attempts_items

    instance_scope.forget_owner_cache()
    (patcher,) = _two_instances_with_items()
    with patcher:
        items = _collect_min_attempts_items()
    instance_scope.forget_owner_cache()
    # B's two searches-to-do are not satisfied by A's two searches today
    assert sorted(i["instance_name"] for i in items) == ["Sonarr 4K", "Sonarr 4K"]
