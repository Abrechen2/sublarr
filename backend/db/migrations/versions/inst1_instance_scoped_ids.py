"""Scope the Sonarr/Radarr id tables by instance (Forgejo #69).

Ids are only unique within one Sonarr or Radarr instance. With two instances,
series 12 of A and series 12 of B shared one language profile, one settings row and
one fansub preference. Each table gets ``instance_name`` and the primary key becomes
(instance_name, id).

Existing rows keep the empty name: that is the *default* instance, whatever it is
called today, so nothing is rewritten and renaming it later orphans nothing. Only
rows of further instances carry their own name.

Revision ID: inst1_instance_scoped_ids
Revises: pg1_wanted_probe_state
"""

from __future__ import annotations

import contextlib
import warnings

import sqlalchemy as sa
from alembic import op

revision = "inst1_instance_scoped_ids"
down_revision = "pg1_wanted_probe_state"
branch_labels = None
depends_on = None

#: (table, id column)
TABLES = (
    ("series_language_profiles", "sonarr_series_id"),
    ("movie_language_profiles", "radarr_movie_id"),
    ("series_settings", "sonarr_series_id"),
    ("movie_settings", "radarr_movie_id"),
    ("fansub_preferences", "sonarr_series_id"),
)
_COLUMN = "instance_name"


@contextlib.contextmanager
def _quiet_pk_warning():
    """The batch rebuild reflects the old single-column key and then swaps it, which
    SQLAlchemy reports as an SAWarning on the temporary table. The swap is the point."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*specifies columns.*primary_key=True.*")
        yield


def _inspector():
    return sa.inspect(op.get_bind())


def _pk_name(table: str) -> str | None:
    return _inspector().get_pk_constraint(table).get("name")


def _recreate() -> str:
    # SQLite cannot alter a primary key; the batch rebuilds the table.
    return "always" if op.get_bind().dialect.name == "sqlite" else "auto"


def upgrade_scope() -> None:
    for table, id_col in TABLES:
        insp = _inspector()
        if not insp.has_table(table):
            continue
        if any(c["name"] == _COLUMN for c in insp.get_columns(table)):
            continue
        pk_name = _pk_name(table)
        with _quiet_pk_warning(), op.batch_alter_table(table, recreate=_recreate()) as batch:
            batch.add_column(sa.Column(_COLUMN, sa.String(100), nullable=False, server_default=""))
            if pk_name and op.get_bind().dialect.name != "sqlite":
                batch.drop_constraint(pk_name, type_="primary")
            batch.create_primary_key(f"pk_{table}", [_COLUMN, id_col])


def downgrade_scope() -> None:
    """Back to one key per id. Only a row that shares its id with another one is dropped
    (the default instance's row wins, then the first instance by name): the old shape
    cannot hold two rows for one id. Rows of further instances with their own id stay."""
    for table, id_col in TABLES:
        insp = _inspector()
        if not insp.has_table(table):
            continue
        if not any(c["name"] == _COLUMN for c in insp.get_columns(table)):
            continue
        op.get_bind().execute(  # sql-identifiers-only
            sa.text(
                f"DELETE FROM {table} WHERE {_COLUMN} != '' AND EXISTS ("
                f"SELECT 1 FROM {table} o WHERE o.{id_col} = {table}.{id_col} "
                f"AND (o.{_COLUMN} = '' OR o.{_COLUMN} < {table}.{_COLUMN}))"
            )
        )
        pk_name = _pk_name(table)
        with _quiet_pk_warning(), op.batch_alter_table(table, recreate=_recreate()) as batch:
            if pk_name and op.get_bind().dialect.name != "sqlite":
                batch.drop_constraint(pk_name, type_="primary")
            batch.drop_column(_COLUMN)
            batch.create_primary_key(f"pk_{table}", [id_col])


def upgrade() -> None:
    upgrade_scope()


def downgrade() -> None:
    downgrade_scope()
