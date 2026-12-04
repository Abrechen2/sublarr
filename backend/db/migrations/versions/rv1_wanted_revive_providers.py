"""Remember which provider revived a wanted item.

When a provider becomes usable, exhausted wanted items are put back in
rotation and their next search used to query every enabled provider, so
enabling one provider spent another's download quota on items it was never
waiting for. This column holds the names (JSON list) of the provider(s) that
triggered the revive; the next search queries only those and then clears it.

Data: adds a nullable column, rewrites nothing. NULL means normal rotation,
which is what every existing row gets. No upgrade note needed.

Revision ID: rv1_revive_providers
Revises: sqa1_subtitle_quality_accepted
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "rv1_revive_providers"
down_revision = "sqa1_subtitle_quality_accepted"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("wanted_items")}
    if "revive_providers" not in columns:
        op.add_column("wanted_items", sa.Column("revive_providers", sa.Text(), nullable=True))


def downgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("wanted_items")}
    if "revive_providers" in columns:
        with op.batch_alter_table("wanted_items") as batch_op:
            batch_op.drop_column("revive_providers")
