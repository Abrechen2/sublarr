"""Remove the ``ollama_model`` setting, keeping its value for the Ollama backend.

The translation backend reads ``backend.ollama.model``; ``ollama_model`` was a
second place to write the model that changed nothing (#92). A stored value
becomes the backend model when that is missing or empty, then the old row is
deleted. Writers, closed in the same release: PUT /config, the backend config
route (which mirrored the value) and the backup imports.

Revision ID: om1_remove_ollama_model
Revises: rs1_reopen_refused_sidecars
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "om1_remove_ollama_model"
down_revision = "rs1_reopen_refused_sidecars"
branch_labels = None
depends_on = None

_config = sa.table(
    "config_entries",
    sa.column("key", sa.Text),
    sa.column("value", sa.Text),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


def move_ollama_model(conn) -> int:
    """Move the stored value; return how many old rows were removed."""
    if "config_entries" not in sa.inspect(conn).get_table_names():
        return 0
    values = dict(
        conn.execute(
            sa.select(_config.c.key, _config.c.value).where(
                _config.c.key.in_(("ollama_model", "backend.ollama.model"))
            )
        ).fetchall()
    )
    if "ollama_model" not in values:
        return 0
    legacy = (values["ollama_model"] or "").strip()
    if legacy and not (values.get("backend.ollama.model") or "").strip():
        conn.execute(_config.delete().where(_config.c.key == "backend.ollama.model"))
        conn.execute(
            _config.insert().values(
                key="backend.ollama.model", value=legacy, updated_at=datetime.now(UTC)
            )
        )
    conn.execute(_config.delete().where(_config.c.key == "ollama_model"))
    return 1


def upgrade() -> None:
    if move_ollama_model(op.get_bind()):
        print("om1_remove_ollama_model: removed the old ollama_model setting")


def downgrade() -> None:
    """Not reversible — the value lives on as ``backend.ollama.model``."""
