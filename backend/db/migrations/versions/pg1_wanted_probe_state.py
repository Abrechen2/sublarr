"""Add the probe gate columns to wanted_items.

``probe_state`` separates a verified gap (the file was probed) from an item
that was never evaluated ('analyzing') and one that could not be evaluated
('unanalyzable'); ``probe_reason`` carries a short reason code. Existing rows
stay NULL ("not classified"): the old data does not record whether a probe
ever ran, so this migration does not guess. The next scan classifies them.

Idempotent: a column that already exists is skipped (SQLite and PostgreSQL).

Revision ID: pg1_wanted_probe_state
Revises: sqa1_subtitle_quality_accepted
"""

import sqlalchemy as sa
from alembic import op

revision = "pg1_wanted_probe_state"
down_revision = "sqa1_subtitle_quality_accepted"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("wanted_items")}


def upgrade() -> None:
    existing = _columns()
    if {"probe_state", "probe_reason"} <= existing:
        return
    with op.batch_alter_table("wanted_items") as batch:
        if "probe_state" not in existing:
            batch.add_column(sa.Column("probe_state", sa.String(20), nullable=True))
        if "probe_reason" not in existing:
            batch.add_column(sa.Column("probe_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    existing = _columns()
    if not ({"probe_state", "probe_reason"} & existing):
        return
    with op.batch_alter_table("wanted_items") as batch:
        if "probe_reason" in existing:
            batch.drop_column("probe_reason")
        if "probe_state" in existing:
            batch.drop_column("probe_state")
