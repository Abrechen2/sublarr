"""sj1 adds scheduler_job_runs.result_json; up twice is a no-op, down removes it."""

from __future__ import annotations

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text

_TABLE = """
CREATE TABLE scheduler_job_runs (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    job_id VARCHAR(64) NOT NULL, started_at DATETIME NOT NULL, finished_at DATETIME,
    duration_ms INTEGER, status VARCHAR(32) NOT NULL,
    triggered_by VARCHAR(16) NOT NULL DEFAULT 'schedule',
    error_type VARCHAR(128), error_msg TEXT
)
"""


def _columns(conn) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns("scheduler_job_runs")}


def _apply(engine, fn) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def test_up_twice_then_down_keeps_rows(tmp_path):
    from db.migrations.versions import sj1_job_run_result as mig

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'j.db'}")
    with engine.begin() as conn:
        conn.execute(text(_TABLE))
        conn.execute(
            text(
                "INSERT INTO scheduler_job_runs (job_id, started_at, status)"
                " VALUES ('wanted_search', '2026-01-01', 'ok')"
            )
        )

    _apply(engine, mig.upgrade)
    _apply(engine, mig.upgrade)
    with engine.connect() as conn:
        assert "result_json" in _columns(conn)
        assert conn.execute(text("SELECT result_json FROM scheduler_job_runs")).scalar() is None

    _apply(engine, mig.downgrade)
    with engine.connect() as conn:
        assert "result_json" not in _columns(conn)
        assert conn.execute(text("SELECT count(*) FROM scheduler_job_runs")).scalar() == 1


def test_missing_table_is_skipped(tmp_path):
    from db.migrations.versions import sj1_job_run_result as mig

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'e.db'}")
    _apply(engine, mig.upgrade)
    _apply(engine, mig.downgrade)
