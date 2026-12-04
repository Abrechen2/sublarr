"""One process at a time creates or patches the schema of an untracked database.

App and worker both run ``create_app()``. On a database Alembic does not track
they both take the ``create_all()`` branch at the same moment, and on PostgreSQL
the loser dies on a duplicate type (Codex VM 2026-11-28, ``sidecar_origins``;
Docker restarted it and it came up healthy, but it is a crash in the log of every
untracked install whose upgrade adds a table or type). Alembic migrations take
the same lock (``db/migrations/env.py``), so a migrator and a ``create_all`` pass
exclude each other as well. SQLite is single-writer and needs no lock.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger(__name__)

#: crc32("sublarr.migrations") — the key ``db/migrations/env.py`` locks on.
ADVISORY_KEY = 0x5FA0B4A2


@contextmanager
def schema_lock(engine) -> Iterator[None]:
    """Hold the schema advisory lock (PostgreSQL) for the duration of the block.

    A session-level lock on a connection of its own: ``create_all()`` and the
    column patch use other connections of the pool, and the lock must outlive
    all of them. Released in ``finally``; a dropped connection frees it too.
    """
    if engine.dialect.name != "postgresql":
        yield
        return
    from sqlalchemy import text

    with engine.connect() as lock_conn:
        logger.info("Waiting for the schema advisory lock…")
        lock_conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": ADVISORY_KEY})
        try:
            yield
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_KEY})
            lock_conn.commit()
