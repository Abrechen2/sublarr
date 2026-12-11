"""Every booked health fix records one health_fixed row (package C)."""

from __future__ import annotations

import json


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _fix(reversible: bool):
    from services.subtitle_health import store

    return store.record_fix(
        finding_id=None,
        fixer="reencode",
        action="reencode",
        target_path="/media/tv/Frieren/Season 01/Frieren - S01E02.de.srt",
        trashed_original_path=None,
        original_hash="a",
        fixed_hash="b",
        reversible=reversible,
    )


def test_a_reversible_fix_carries_its_rollback(app_ctx):
    fix_id = _fix(True)
    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "health_fixed"
    assert row.language == "de"
    assert row.subject_title == "Frieren"
    assert json.loads(row.params_json) == {"fix": "reencode"}
    assert row.undo_kind == "health_fix"
    assert row.undo_ref == str(fix_id)


def test_an_irreversible_fix_has_no_undo(app_ctx):
    _fix(False)
    assert _rows()[0].undo_kind is None


def test_a_sweep_tick_records_one_summary(app_ctx):
    from unittest.mock import MagicMock, patch

    from services.subtitle_health import sweep

    client = MagicMock()
    client.list_series.return_value = [{"id": 1}]
    client.list_episodes.return_value = [{"id": 11}, {"id": 12}]
    client.get_episode_file_path.return_value = "/m/e11.mkv"
    with (
        patch("services.subtitle_health.sweep._sweep_enabled", return_value=True),
        patch("services.subtitle_health.sweep.get_sonarr_client", return_value=client),
        patch("services.subtitle_health.sweep.os.path.exists", return_value=True),
        patch("services.subtitle_health.sweep.scan_episode"),
        patch("services.subtitle_health.sweep._auto_fix_enabled", return_value=False),
    ):
        sweep.subtitle_health_sweep_tick()
    rows = _rows()
    assert [(r.action, r.summary_key) for r in rows] == [("health_scanned", "health_sweep")]
    params = json.loads(rows[0].params_json)
    assert params["scanned"] >= 1 and params["auto_fix"] is False
