"""Subtitle-health findings remember the Sonarr instance of their episode (Forgejo #69).

Episode ids repeat across instances, so a finding keyed by the id alone was shown for,
rewritten by and dismissed through every instance that has that id. The new column
holds the instance scope ("" = the default instance, which is what every earlier row
belongs to), so no data changes.

Revision ID: inst3_health_findings_instance_name
Revises: inst2_queue_instance_name
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "inst3_health_findings_instance_name"
down_revision = "inst2_queue_instance_name"
branch_labels = None
depends_on = None

_TABLE = "subtitle_health_findings"
_COLUMN = "instance_name"


def _has_column() -> bool:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_TABLE):
        return False
    return any(c["name"] == _COLUMN for c in inspector.get_columns(_TABLE))


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.add_column(sa.Column(_COLUMN, sa.String(100), nullable=False, server_default=""))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
