"""The log filter must not touch the transaction of the code that logs."""

from __future__ import annotations

import sqlalchemy as sa

from config_settings import is_sensitive_config_key
from secret_redaction import _hub_secret_values

_KEY = "hub.titulky.password"


def test_reads_the_stored_credentials(app_ctx):
    from db.config import save_config_entry

    assert is_sensitive_config_key(_KEY)
    save_config_entry(_KEY, " s3cret-value ")
    save_config_entry("hub.titulky.enabled", "true")
    assert _hub_secret_values(is_sensitive_config_key) == {"s3cret-value"}


def test_leaves_the_callers_session_alone_when_the_table_is_missing(app_ctx):
    # The first start: records are logged before the tables exist. On PostgreSQL a failed
    # statement in the shared session made every later one fail, and the app exited.
    from extensions import db

    db.session.remove()
    with db.engine.begin() as conn:
        conn.execute(sa.text("DROP TABLE config_entries"))
    assert _hub_secret_values(is_sensitive_config_key) == set()
    assert not db.session().in_transaction()
