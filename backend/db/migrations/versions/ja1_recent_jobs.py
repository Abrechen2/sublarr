"""Look up recent translation results without sorting the full job history."""

import sqlalchemy as sa
from alembic import op

revision = "ja1_recent_jobs"
down_revision = "ts1_retry_missing_dialogue"
branch_labels = None
depends_on = None


def ensure_index(conn) -> None:
    if sa.inspect(conn).has_table("jobs"):
        conn.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS idx_jobs_status_finished "
                "ON jobs (status, coalesce(completed_at, created_at), id)"
            )
        )


def upgrade() -> None:
    ensure_index(op.get_bind())


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_jobs_status_finished")
