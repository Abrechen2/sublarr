"""The automation queue remembers the Sonarr/Radarr instance of a cleanup row (Forgejo #69).

A foreign-track cleanup row carries the series or movie id; with two instances that id
alone names two titles, so the drain read the default instance's track-policy override.
Schema only, nullable, no data change: rows queued before it are the default instance's.

Revision ID: inst2_queue_instance_name
Revises: inst1_instance_scoped_ids
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "inst2_queue_instance_name"
down_revision = "inst1_instance_scoped_ids"
branch_labels = None
depends_on = None

_TABLE = "subtitle_automation_queue"
_COLUMN = "instance_name"


def _has_column() -> bool:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_TABLE):
        return False
    return any(c["name"] == _COLUMN for c in inspector.get_columns(_TABLE))


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.add_column(sa.Column(_COLUMN, sa.String(100), nullable=True))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
