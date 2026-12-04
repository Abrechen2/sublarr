"""The schema lock around create_all on an untracked database (Forgejo #84)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from db.schema_lock import ADVISORY_KEY, schema_lock


def _engine(dialect: str):
    engine = MagicMock()
    engine.dialect.name = dialect
    return engine


def test_sqlite_needs_no_lock():
    engine = _engine("sqlite")
    with schema_lock(engine):
        pass
    engine.connect.assert_not_called()


def test_postgres_locks_on_its_own_connection_and_unlocks():
    engine = _engine("postgresql")
    conn = engine.connect.return_value.__enter__.return_value
    with schema_lock(engine):
        sql = [str(c.args[0]) for c in conn.execute.call_args_list]
        assert sql == ["SELECT pg_advisory_lock(:key)"]
        assert conn.execute.call_args_list[0].args[1] == {"key": ADVISORY_KEY}
    sql = [str(c.args[0]) for c in conn.execute.call_args_list]
    assert sql[-1] == "SELECT pg_advisory_unlock(:key)"


def test_postgres_unlocks_when_the_block_fails():
    engine = _engine("postgresql")
    conn = engine.connect.return_value.__enter__.return_value
    with pytest.raises(RuntimeError), schema_lock(engine):
        raise RuntimeError("create_all failed")
    assert "pg_advisory_unlock" in str(conn.execute.call_args_list[-1].args[0])


def test_the_key_is_the_one_the_migrations_lock_on():
    env = open("db/migrations/env.py", encoding="utf-8").read()
    assert f"{ADVISORY_KEY:#X}" in env.upper().replace("0X", "0X") or hex(ADVISORY_KEY) in env
