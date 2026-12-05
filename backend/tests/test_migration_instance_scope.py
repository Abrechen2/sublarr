"""IDs of Sonarr and Radarr are only unique per instance (Forgejo #69).

The five tables keyed by a bare series or movie id get an ``instance_name`` and a
composite primary key. Existing rows belong to the default instance (the empty
name), so nothing is rewritten and a rename of that instance never orphans data.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from db.migrations.versions.inst1_instance_scoped_ids import (
    TABLES,
    downgrade_scope,
    upgrade_scope,
)

_OLD_DDL = [
    "CREATE TABLE language_profiles (id INTEGER PRIMARY KEY, name TEXT)",
    "CREATE TABLE series_language_profiles (sonarr_series_id INTEGER PRIMARY KEY, "
    "profile_id INTEGER NOT NULL REFERENCES language_profiles(id) ON DELETE CASCADE)",
    "CREATE TABLE movie_language_profiles (radarr_movie_id INTEGER PRIMARY KEY, "
    "profile_id INTEGER NOT NULL REFERENCES language_profiles(id) ON DELETE CASCADE)",
    "CREATE TABLE series_settings (sonarr_series_id INTEGER PRIMARY KEY, "
    "absolute_order INTEGER NOT NULL DEFAULT 0, processing_config TEXT)",
    "CREATE TABLE movie_settings (radarr_movie_id INTEGER PRIMARY KEY, processing_config TEXT)",
    "CREATE TABLE fansub_preferences (sonarr_series_id INTEGER PRIMARY KEY, "
    "preferred_groups_json TEXT NOT NULL DEFAULT '[]', bonus INTEGER NOT NULL DEFAULT 20, "
    "updated_at TEXT NOT NULL DEFAULT '')",
]


@pytest.fixture
def conn(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with engine.begin() as c:
        for ddl in _OLD_DDL:
            c.execute(sa.text(ddl))
        c.execute(sa.text("INSERT INTO language_profiles (id, name) VALUES (1, 'p')"))
        c.execute(sa.text("INSERT INTO series_language_profiles VALUES (12, 1)"))
        c.execute(sa.text("INSERT INTO movie_language_profiles VALUES (7, 1)"))
        c.execute(sa.text("INSERT INTO series_settings VALUES (12, 1, 'cfg')"))
        c.execute(sa.text("INSERT INTO movie_settings VALUES (7, '{}')"))
        c.execute(sa.text("INSERT INTO fansub_preferences VALUES (12, '[\"x\"]', 30, 't')"))
        yield c


def _run(conn, fn):
    ctx = MigrationContext.configure(conn)
    with Operations.context(ctx):
        fn()


def test_every_table_gets_the_column_and_keeps_its_rows(conn):
    _run(conn, upgrade_scope)
    insp = sa.inspect(conn)
    for table, id_col in TABLES:
        cols = {c["name"]: c for c in insp.get_columns(table)}
        assert "instance_name" in cols
        assert cols["instance_name"]["nullable"] is False
        assert sorted(insp.get_pk_constraint(table)["constrained_columns"]) == sorted(
            ["instance_name", id_col]
        )
        assert conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar() == 1
        assert conn.execute(sa.text(f"SELECT instance_name FROM {table}")).scalar() == ""


def test_existing_values_survive(conn):
    _run(conn, upgrade_scope)
    assert conn.execute(
        sa.text("SELECT absolute_order, processing_config FROM series_settings")
    ).one() == (1, "cfg")
    assert conn.execute(sa.text("SELECT bonus FROM fansub_preferences")).scalar() == 30


def test_the_same_id_can_live_in_two_instances(conn):
    _run(conn, upgrade_scope)
    conn.execute(
        sa.text(
            "INSERT INTO series_language_profiles (instance_name, sonarr_series_id, profile_id) VALUES ('Sonarr 4K', 12, 1)"
        )
    )
    rows = (
        conn.execute(
            sa.text("SELECT instance_name FROM series_language_profiles ORDER BY instance_name")
        )
        .scalars()
        .all()
    )
    assert rows == ["", "Sonarr 4K"]
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(
            sa.text(
                "INSERT INTO series_language_profiles (instance_name, sonarr_series_id, profile_id) VALUES ('Sonarr 4K', 12, 1)"
            )
        )


def test_the_profile_foreign_key_still_cascades(conn):
    _run(conn, upgrade_scope)
    fks = sa.inspect(conn).get_foreign_keys("series_language_profiles")
    assert any(fk["referred_table"] == "language_profiles" for fk in fks)


def test_running_it_twice_changes_nothing(conn):
    _run(conn, upgrade_scope)
    _run(conn, upgrade_scope)
    assert conn.execute(sa.text("SELECT count(*) FROM series_settings")).scalar() == 1


def test_downgrade_keeps_the_default_instance_only(conn):
    _run(conn, upgrade_scope)
    conn.execute(
        sa.text(
            "INSERT INTO series_language_profiles (instance_name, sonarr_series_id, profile_id) VALUES ('Sonarr 4K', 12, 1)"
        )
    )
    _run(conn, downgrade_scope)
    insp = sa.inspect(conn)
    assert "instance_name" not in {c["name"] for c in insp.get_columns("series_language_profiles")}
    assert insp.get_pk_constraint("series_language_profiles")["constrained_columns"] == [
        "sonarr_series_id"
    ]
    assert conn.execute(sa.text("SELECT count(*) FROM series_language_profiles")).scalar() == 1


def test_downgrade_keeps_a_row_of_another_instance_that_collides_with_nothing(conn):
    _run(conn, upgrade_scope)
    conn.execute(
        sa.text(
            "INSERT INTO series_language_profiles (instance_name, sonarr_series_id, profile_id) "
            "VALUES ('Sonarr 4K', 12, 1), ('Sonarr 4K', 99, 1), ('Anime', 99, 1)"
        )
    )
    _run(conn, downgrade_scope)
    ids = (
        conn.execute(sa.text("SELECT sonarr_series_id FROM series_language_profiles ORDER BY 1"))
        .scalars()
        .all()
    )
    assert 99 in ids and ids.count(99) == 1  # the first instance by name keeps id 99
    assert ids.count(12) == 1  # the default instance's row won
