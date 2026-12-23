"""Optional MCP connector grants, stored without plaintext credentials."""

import sqlalchemy as sa
from alembic import op

revision = "mcp1_connector_access"
down_revision = "mq1_min_original_quality"
branch_labels = None
depends_on = None


def upgrade():
    tables = sa.inspect(op.get_bind()).get_table_names()
    if "assistant_connectors" not in tables:
        op.create_table(
            "assistant_connectors",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("label", sa.String(80), nullable=False),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("digest", sa.String(64), nullable=False, unique=True),
            sa.Column("expires", sa.BigInteger(), nullable=False),
            sa.Column("revoked", sa.Boolean(), nullable=False),
        )
    if "assistant_proposals" not in tables:
        op.create_table(
            "assistant_proposals",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column(
                "owner",
                sa.String(32),
                sa.ForeignKey("assistant_connectors.id"),
                nullable=False,
                index=True,
            ),
            sa.Column("path", sa.Text(), nullable=False),
            sa.Column("fingerprint", sa.String(64), nullable=False),
            sa.Column("language", sa.String(64), nullable=False),
            sa.Column("expires", sa.BigInteger(), nullable=False),
            sa.Column("status", sa.String(24), nullable=False),
        )


def downgrade():
    op.drop_table("assistant_proposals")
    op.drop_table("assistant_connectors")
