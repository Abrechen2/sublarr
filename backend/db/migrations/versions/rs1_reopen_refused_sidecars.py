"""Retry sidecar translations refused for holding no dialogue.

Until now only the SRT with the identical name was tried after a signs track,
so a full ``.en.srt`` beside ``.eng.ass`` was never read. Those queue rows are
terminal while the refused file stays unchanged, so they need one reset.
"""

import sqlalchemy as sa
from alembic import op

revision = "rs1_reopen_refused_sidecars"
down_revision = "ja1_recent_jobs"
branch_labels = None
depends_on = None

_w = sa.table(
    "wanted_items",
    *(
        sa.column(name)
        for name in ("id", "status", "subtitle_type", "file_path", "target_language")
    ),
)
_q = sa.table(
    "subtitle_automation_queue",
    *(
        sa.column(name)
        for name in (
            "wanted_item_id",
            "file_path",
            "target_language",
            "task_type",
            "state",
            "last_error",
            "next_retry_at",
            "attempt_count",
            "input_digest",
        )
    ),
)


def reopen(conn) -> int:
    w, q = _w.c, _q.c
    still_wanted = sa.exists().where(
        w.id == q.wanted_item_id,
        w.file_path == q.file_path,
        w.target_language == q.target_language,
        w.status == "wanted",
        w.subtitle_type == "full",
    )
    return conn.execute(
        sa.update(_q)
        .where(
            q.task_type == "sidecar_translate",
            q.state == "failed",
            q.next_retry_at.is_(None),
            sa.or_(
                q.last_error.in_(
                    ("No dialog lines found to translate", "No dialog lines found in SRT")
                ),
                q.last_error.like("Source subtitle looks like signs only, not the full dialogue:%"),
            ),
            still_wanted,
        )
        .values(state="pending", attempt_count=0, last_error=None, input_digest=None)
    ).rowcount


def upgrade() -> None:
    reopen(op.get_bind())


def downgrade() -> None:
    # A reopened row has run or is waiting to; there is nothing to restore.
    pass
