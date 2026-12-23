"""Remember download input across pipeline rewrites."""

import sqlalchemy as sa
from alembic import op

revision = "rc4_download_digests"
down_revision = "mcp2_last_used"
branch_labels = None
depends_on = None


def upgrade():
    fields = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("subtitle_hashes")}
    for name in ("download_input_sha", "download_output_sha"):
        if name not in fields:
            op.add_column("subtitle_hashes", sa.Column(name, sa.String(64), nullable=True))


def downgrade():
    for name in ("download_output_sha", "download_input_sha"):
        op.drop_column("subtitle_hashes", name)
