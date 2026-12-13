"""language_profiles.mt_min_original_quality: the quality a original needs to replace a machine translation.

A share (0-100) of a perfect score. The absolute ``mt_min_original_score`` cannot say
"a good match" for both episodes (perfect = 359) and movies (perfect = 119); a percentage can.
0 keeps the old behaviour (only the absolute floor applies).

Revision ID: mq1_min_original_quality
Revises: sj1_job_run_result
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "mq1_min_original_quality"
down_revision = "sj1_job_run_result"
branch_labels = None
depends_on = None

_TABLE = "language_profiles"
_COLUMN = "mt_min_original_quality"


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    if _COLUMN not in _columns():
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.add_column(
                sa.Column(_COLUMN, sa.Integer(), nullable=False, server_default="0")
            )


def downgrade() -> None:
    if _COLUMN in _columns():
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.drop_column(_COLUMN)
