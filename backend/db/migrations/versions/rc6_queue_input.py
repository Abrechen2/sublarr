"""Remember the input version of local translation and extraction work."""

import sqlalchemy as sa
from alembic import op

revision = "rc6_queue_input"
down_revision = "rc4_download_digests"
branch_labels = None
depends_on = None


def upgrade():
    table = "subtitle_automation_queue"
    if not any(c["name"] == "input_digest" for c in sa.inspect(op.get_bind()).get_columns(table)):
        op.add_column(table, sa.Column("input_digest", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("subtitle_automation_queue", "input_digest")
