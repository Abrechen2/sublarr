"""scheduler_job_runs.result_json: what a run reported ("12 found").

The tick wrapper stores the counts a job function returns (see
``services/scheduler/results.py``) so the statistics can show results per
job. Nullable without a server default, so on PostgreSQL the ADD COLUMN is a
catalog-only change; existing rows keep NULL (no result known).

Revision ID: sj1_job_run_result
Revises: al1_action_log
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "sj1_job_run_result"
down_revision = "al1_action_log"
branch_labels = None
depends_on = None

_TABLE = "scheduler_job_runs"
_COLUMN = "result_json"


def _columns() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if _TABLE not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(_TABLE)}


def upgrade() -> None:
    columns = _columns()
    if not columns or _COLUMN in columns:
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.add_column(sa.Column(_COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    if _COLUMN not in _columns():
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column(_COLUMN)
