"""al1 turns activity_log into the action log: columns, indexes, backfill; up, down, again."""

from __future__ import annotations

import json
import os

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text

_PREVIOUS = "inst3_health_instance"
_OLD_TABLE = """
CREATE TABLE activity_log (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL, file_path TEXT, status TEXT NOT NULL DEFAULT 'success',
    details_json TEXT, created_at DATETIME NOT NULL
)
"""
_OLD_ROWS = [
    ("download", "success", {"language": "de", "provider": "jimaku"}),
    ("download", "rollback", {"language": "en"}),
    ("delete", "success", {"action": "stream_sweep"}),
    ("delete", "success", {"action": "audio_cleanup"}),
    ("delete", "success", None),
    ("search", "success", {"found": 3}),
    ("scan", "success", None),
    ("translate", "warning", {"untranslated": 2}),
    ("extract", "success", None),
]
_NEW_COLUMNS = {
    "action",
    "triggered_by",
    "job_id",
    "job_run_id",
    "series_id",
    "movie_id",
    "episode_id",
    "standalone_series_id",
    "standalone_movie_id",
    "instance_name",
    "subject_title",
    "language",
    "summary_key",
    "params_json",
    "undo_kind",
    "undo_ref",
    "undo_expires_at",
    "undone_at",
}
_INDEXES = {
    "ix_activity_log_created_at",
    "ix_activity_log_action_created",
    "ix_activity_log_series",
}


def _app(db_path: str):
    from flask import Flask

    from extensions import db as sa_db
    from extensions import migrate as sa_migrate

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"
    sa_db.init_app(app)
    sa_migrate.init_app(app, sa_db, directory="db/migrations", render_as_batch=True)
    with app.app_context():
        import db.models  # noqa: F401
    return app


def _cfg(db_path: str) -> Config:
    here = os.path.dirname(__file__)
    cfg = Config(os.path.join(here, "..", "db", "migrations", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "..", "db", "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def _columns(conn) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns("activity_log")}


def _indexes(conn) -> set[str]:
    return {ix["name"] for ix in inspect(conn).get_indexes("activity_log")}


def _seed_old_schema(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE activity_log"))
        conn.execute(text(_OLD_TABLE))
        for event_type, status, details in _OLD_ROWS:
            conn.execute(
                text(
                    "INSERT INTO activity_log (event_type, file_path, status, details_json,"
                    " created_at) VALUES (:e, '/m/x.de.srt', :s, :d, '2026-01-01 00:00:00')"
                ),
                {"e": event_type, "s": status, "d": json.dumps(details) if details else None},
            )
        if inspect(conn).has_table("alembic_version"):
            conn.execute(text("DELETE FROM alembic_version"))
        else:
            conn.execute(
                text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
            )
        conn.execute(
            text("INSERT INTO alembic_version (version_num) VALUES (:r)"), {"r": _PREVIOUS}
        )


def test_upgrade_backfills_and_downgrade_keeps_every_row(tmp_path):
    db_path = str(tmp_path / "m.db")
    app = _app(db_path)
    with app.app_context():
        from extensions import db

        engine = db.engine
        db.create_all()
        _seed_old_schema(engine)
        cfg = _cfg(db_path)
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert _columns(conn) >= _NEW_COLUMNS
            assert _indexes(conn) >= _INDEXES
            rows = conn.execute(
                text("SELECT action, summary_key, language FROM activity_log ORDER BY id")
            ).fetchall()
        assert [r[0] for r in rows] == [
            "downloaded",
            "rolled_back",
            "stream_swept",
            "audio_cleaned",
            "trashed",
            "searched",
            "scanned",
            "translated",
            "extracted",
        ]
        assert all(r[1] == r[0] for r in rows)
        assert [r[2] for r in rows[:3]] == ["de", "en", None]

        command.downgrade(cfg, _PREVIOUS)
        with engine.connect() as conn:
            assert not (_NEW_COLUMNS & _columns(conn))
            assert not (_INDEXES & _indexes(conn))
            assert conn.execute(text("SELECT count(*) FROM activity_log")).scalar() == len(
                _OLD_ROWS
            )
        # And up again: the downgrade left a schema the upgrade accepts.
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert _columns(conn) >= _NEW_COLUMNS


def test_upgrade_twice_is_a_no_op(tmp_path):
    from db.migrations.versions import al1_action_log as mig

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'i.db'}")
    with engine.begin() as conn:
        conn.execute(text(_OLD_TABLE))
        conn.execute(
            text(
                "INSERT INTO activity_log (event_type, status, created_at)"
                " VALUES ('scan', 'success', '2026-01-01')"
            )
        )
    for _ in range(2):
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
    with engine.connect() as conn:
        assert _columns(conn) >= _NEW_COLUMNS
        assert conn.execute(text("SELECT action FROM activity_log")).scalar() == "scanned"


def test_backfill_runs_in_batches(tmp_path):
    from db.migrations.versions.al1_action_log import backfill_actions

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'b.db'}")
    with engine.begin() as conn:
        conn.execute(text(_OLD_TABLE))
        conn.execute(text("ALTER TABLE activity_log ADD COLUMN action VARCHAR(40)"))
        conn.execute(text("ALTER TABLE activity_log ADD COLUMN summary_key VARCHAR(64)"))
        conn.execute(text("ALTER TABLE activity_log ADD COLUMN language VARCHAR(16)"))
        for _ in range(25):
            conn.execute(
                text(
                    "INSERT INTO activity_log (event_type, status, created_at)"
                    " VALUES ('extract', 'success', '2026-01-01')"
                )
            )
        assert backfill_actions(conn, batch_size=4) == 25
        assert backfill_actions(conn, batch_size=4) == 0
        assert (
            conn.execute(text("SELECT count(*) FROM activity_log WHERE action IS NULL")).scalar()
            == 0
        )


def test_untracked_databases_get_the_backfill_and_indexes():
    from db.untracked_data_repairs import REPAIRS

    assert "al1_action_log" in [rev for rev, _ in REPAIRS]


def test_untracked_repair_creates_indexes_and_backfills(tmp_path):
    from db.untracked_data_repairs import REPAIRS

    repair = dict(REPAIRS)["al1_action_log"]
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'u.db'}")
    with engine.begin() as conn:
        conn.execute(text(_OLD_TABLE))
        # What untracked_columns adds from the model before repairs run.
        for col in ("action", "summary_key", "language", "series_id"):
            conn.execute(text(f"ALTER TABLE activity_log ADD COLUMN {col} TEXT"))
        conn.execute(
            text(
                "INSERT INTO activity_log (event_type, status, created_at)"
                " VALUES ('search', 'success', '2026-01-01')"
            )
        )
        assert repair(conn) == 1
        assert _indexes(conn) >= _INDEXES
        assert conn.execute(text("SELECT action FROM activity_log")).scalar() == "searched"
