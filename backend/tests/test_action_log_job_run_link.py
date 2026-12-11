"""Action-log rows written during a scheduled run point at its scheduler_job_runs row."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def test_rows_of_the_run_get_its_job_run_id(app_ctx):
    from db.models.activity import ActivityLog
    from db.models.scheduler import JobRun
    from extensions import db
    from services.action_log import record_action
    from services.scheduler.ticks import _write_job_run

    before = record_action("searched", subject_title="earlier")
    db.session.query(ActivityLog).filter_by(id=before).update(
        {"job_id": "wanted_search", "created_at": datetime.now(UTC) - timedelta(hours=1)}
    )
    started = datetime.now(UTC) - timedelta(seconds=5)
    inside = record_action("searched", subject_title="this run")
    other = record_action("searched", subject_title="other job")
    db.session.query(ActivityLog).filter(ActivityLog.id == inside).update(
        {"job_id": "wanted_search"}
    )
    db.session.query(ActivityLog).filter(ActivityLog.id == other).update({"job_id": "scanner"})
    db.session.commit()

    _write_job_run(
        job_id="wanted_search",
        started_at=started,
        finished_at=datetime.now(UTC) + timedelta(seconds=1),
        status="success",
        triggered_by="schedule",
    )
    run = db.session.query(JobRun).filter_by(job_id="wanted_search").one()
    links = {r.id: r.job_run_id for r in db.session.query(ActivityLog).all()}
    assert links == {before: None, inside: run.id, other: None}
