"""activity_log retention: the setting, the purge and the scheduled job."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def _add(age_days: int):
    from db.models.activity import ActivityLog
    from extensions import db

    db.session.add(
        ActivityLog(
            event_type="scan",
            action="scanned",
            status="success",
            created_at=datetime.now(UTC) - timedelta(days=age_days),
        )
    )
    db.session.commit()


def _count():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).count()


def test_setting_defaults_to_a_year_and_allows_zero():
    from config_settings import UISettings

    assert UISettings().activity_log_retention_days == 365
    assert UISettings(activity_log_retention_days=0).activity_log_retention_days == 0


def test_purge_deletes_only_rows_past_the_window_in_batches(app_ctx):
    from utils.scheduler_retention_activity import delete_old_activity

    for age in (400, 380, 370, 10, 0):
        _add(age)
    assert delete_old_activity(retention_days=365, batch_size=2) == 3
    assert _count() == 2


def test_zero_keeps_everything(app_ctx):
    from utils.scheduler_retention_activity import delete_old_activity

    _add(5000)
    assert delete_old_activity(retention_days=0) == 0
    assert _count() == 1


def test_purge_reads_the_setting(app_ctx, monkeypatch):
    from config import get_settings
    from utils.scheduler_retention_activity import delete_old_activity

    monkeypatch.setattr(get_settings(), "activity_log_retention_days", 30)
    _add(31)
    _add(29)
    assert delete_old_activity() == 1


def test_job_is_registered():
    from services.scheduler import _build_default_jobs
    from utils.scheduler_retention_activity import delete_old_activity

    spec = next(j for j in _build_default_jobs() if j.id == "activity_log_cleanup")
    assert spec.func is delete_old_activity
