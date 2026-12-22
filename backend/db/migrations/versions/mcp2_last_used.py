"""Last successful use of an assistant connector, in UTC epoch seconds."""

import sqlalchemy as sa
from alembic import op

revision = "mcp2_last_used"
down_revision = "mcp1_connector_access"
branch_labels = None
depends_on = None


def upgrade():
    if not any(
        c["name"] == "last_used"
        for c in sa.inspect(op.get_bind()).get_columns("assistant_connectors")
    ):
        op.add_column(
            "assistant_connectors", sa.Column("last_used", sa.BigInteger(), nullable=True)
        )


def downgrade():
    op.drop_column("assistant_connectors", "last_used")
