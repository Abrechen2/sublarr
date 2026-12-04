"""inst3 adds subtitle_health_findings.instance_name, up and down, and untracked DBs get it too."""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

_PREVIOUS = "inst2_queue_instance_name"
_OLD_TABLE = """
CREATE TABLE subtitle_health_findings (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    episode_id INTEGER, target_kind TEXT NOT NULL, target_path TEXT NOT NULL,
    stream_index INTEGER, lang TEXT NOT NULL, issue_type TEXT NOT NULL,
    severity TEXT NOT NULL, count INTEGER NOT NULL, snippets_json TEXT NOT NULL,
    raw_hash TEXT NOT NULL, status TEXT NOT NULL, scanner_version INTEGER NOT NULL,
    detected_at DATETIME NOT NULL, suggested_fix TEXT
)
"""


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
    return {c["name"] for c in inspect(conn).get_columns("subtitle_health_findings")}


def test_upgrade_and_downgrade_on_a_fresh_sqlite(tmp_path):
    db_path = str(tmp_path / "m.db")
    app = _app(db_path)
    with app.app_context():
        from extensions import db

        engine = db.engine
        db.create_all()
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE subtitle_health_findings"))
            conn.execute(text(_OLD_TABLE))
            conn.execute(
                text(
                    "INSERT INTO subtitle_health_findings (episode_id, target_kind, target_path,"
                    " lang, issue_type, severity, count, snippets_json, raw_hash, status,"
                    " scanner_version, detected_at) VALUES (5, 'sidecar', '/m/x', 'de', 't', 's',"
                    " 1, '[]', '', 'open', 1, '2026-01-01')"
                )
            )
            conn.execute(text("DELETE FROM alembic_version")) if inspect(conn).has_table(
                "alembic_version"
            ) else conn.execute(
                text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
            )
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:r)"), {"r": _PREVIOUS}
            )
        cfg = _cfg(db_path)
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert "instance_name" in _columns(conn)
            assert (
                conn.execute(text("SELECT instance_name FROM subtitle_health_findings")).scalar()
                == ""
            )
        command.downgrade(cfg, _PREVIOUS)
        with engine.connect() as conn:
            assert "instance_name" not in _columns(conn)
            assert conn.execute(text("SELECT count(*) FROM subtitle_health_findings")).scalar() == 1


def test_untracked_database_gets_the_column_from_the_model():
    from db.untracked_columns import missing_column_ddl
    from extensions import db

    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE subtitle_health_findings (id INTEGER PRIMARY KEY)"))
        ddl = missing_column_ddl(inspect(conn), db.metadata, engine.dialect)
    assert any("subtitle_health_findings ADD COLUMN instance_name" in d for d in ddl)
