"""The small activity list must match a full sort, including old and tied jobs."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import event

from db.migrations.versions import ja1_recent_jobs as migration
from db.models.core import Job
from db.repositories.jobs import JobRepository
from extensions import db


def test_index_upgrade_is_repeatable_and_downgrade_preserves_history(app_ctx):
    db.session.add(Job(id="one", file_path="a", created_at=datetime.now(UTC), status="failed"))
    db.session.commit()
    with (
        db.engine.begin() as conn,
        patch.object(migration, "op", Operations(MigrationContext.configure(conn))),
    ):
        migration.downgrade()
        migration.upgrade()
        migration.upgrade()
        if conn.dialect.name == "sqlite":
            assert "idx_jobs_status_finished" in {
                r[1] for r in conn.exec_driver_sql("PRAGMA index_list(jobs)")
            }
        else:
            assert "idx_jobs_status_finished" in {
                i["name"] for i in sa.inspect(conn).get_indexes("jobs")
            }
        migration.downgrade()
        assert conn.scalar(sa.select(Job.file_path).where(Job.id == "one")) == "a"
        migration.upgrade()


def test_recent_uses_single_bounded_query_including_ties_and_missing_completion(app_ctx):
    now = datetime.now(UTC)
    rows = []
    for i in range(120):
        status = ("completed", "failed", "cancelled", "running", "queued")[i % 5]
        start = now - timedelta(seconds=i // 5)
        end = start + timedelta(seconds=i % 4) if i % 3 else None
        rows.append(
            Job(
                id=f"{i:04d}",
                file_path="batch-extract: skipped" if i % 7 == 0 else f"/m/{i}.mkv",
                status=status,
                created_at=start,
                completed_at=end,
            )
        )
    expected = sorted(
        (
            r
            for r in rows
            if r.status in {"completed", "failed", "cancelled"} and r.file_path.startswith("/m/")
        ),
        key=lambda r: (r.completed_at or r.created_at, r.id),
        reverse=True,
    )
    ids = [r.id for r in expected]
    db.session.add_all(rows)
    db.session.commit()
    queries = []

    def record(conn, cursor, stmt, params, ctx, many):
        queries.append((stmt, params))

    engine = db.engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        actual = JobRepository().get_finished_jobs(19)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert [r["id"] for r in actual] == ids[:19]
    assert len(queries) == 1
    if engine.dialect.name == "sqlite":
        stmt, params = queries[0]
        plan = db.session.connection().exec_driver_sql("EXPLAIN QUERY PLAN " + stmt, params)
        assert sum("idx_jobs_status_finished" in row[3] for row in plan) == 3
    assert JobRepository().get_finished_jobs(0) == []
    assert [r["id"] for r in JobRepository().get_finished_jobs(200)] == ids

    # The statement may be shared across polls, but neither results nor the
    # previous request's limit should be retained.
    db.session.add(
        Job(
            id="latest",
            file_path="new.mkv",
            created_at=now + timedelta(seconds=10),
            status="completed",
        )
    )
    db.session.commit()
    assert [r["id"] for r in JobRepository().get_finished_jobs(1)] == ["latest"]
