"""Reschedule a normal Wanted search after a failed sidecar fallback.

Older translations queried providers with only local IDs. Do not retry the
same rejected sidecar or touch a subsequent search, manual hold or success.
Preserve counters and retry markers, including those above the search cap.
"""

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision = "ts1_retry_missing_dialogue"
down_revision = "rc6_queue_input"
branch_labels = None
depends_on = None

_w = sa.table(
    "wanted_items",
    *(
        sa.column(name)
        for name in (
            "id",
            "status",
            "file_path",
            "target_language",
            "subtitle_type",
            "failure_kind",
            "error",
            "last_search_at",
            "last_error_at",
            "retry_after",
            "sonarr_episode_id",
            "radarr_movie_id",
            "standalone_series_id",
            "standalone_movie_id",
        )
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
            "last_finished_at",
            "next_retry_at",
        )
    ),
)


def _recover(conn, now):
    w, q = _w.c, _q.c
    rows = conn.execute(
        sa.select(
            w.id,
            w.retry_after,
            w.last_error_at.cast(sa.String),
            q.last_finished_at.cast(sa.String),
        )
        .select_from(
            _w.join(
                _q,
                sa.and_(
                    q.wanted_item_id == w.id,
                    q.target_language == w.target_language,
                    q.file_path == w.file_path,
                ),
            )
        )
        .where(
            q.state == "failed",
            q.next_retry_at.is_(None),
            q.task_type == "sidecar_translate",
            w.status == "wanted",
            w.subtitle_type == "full",
            w.failure_kind == "translation_error",
            w.error == q.last_error,
            sa.or_(
                w.error.in_(("No dialog lines found to translate", "No dialog lines found in SRT")),
                w.error.like("Source subtitle looks like signs only, not the full dialogue:%"),
            ),
            w.retry_after > now,
            sa.or_(w.last_search_at.is_(None), w.last_search_at < w.last_error_at),
            sa.or_(
                w.sonarr_episode_id.is_not(None),
                w.radarr_movie_id.is_not(None),
                w.standalone_series_id.is_not(None),
                w.standalone_movie_id.is_not(None),
            ),
            w.last_error_at.is_not(None),
            q.last_finished_at.is_not(None),
        )
    ).all()
    affected = 0
    for item_id, previous, error_at, finished in rows:
        try:
            delay = datetime.fromisoformat(finished) - datetime.fromisoformat(error_at)
        except (ValueError, TypeError):
            continue
        if not timedelta() <= delay <= timedelta(minutes=1):
            continue
        # Spread the new searches over twelve hours, never postponing one.
        retry = now + timedelta(minutes=(item_id * 137) % 720)
        result = conn.execute(
            _w.update()
            .where(
                w.id == item_id,
                w.retry_after == previous,
                w.retry_after > retry,
                w.status == "wanted",
            )
            .values(retry_after=retry)
        )
        affected += result.rowcount
    return affected


def upgrade():
    _recover(op.get_bind(), datetime.now(UTC))


def downgrade():
    # A search may already have happened. Restoring a stale delay is unsafe.
    pass
