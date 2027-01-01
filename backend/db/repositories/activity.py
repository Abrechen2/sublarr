"""Repository for ActivityLog (the action log) — inserts, filtered reads, facets, purge."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from db.models.activity import ActivityLog
from extensions import db

logger = logging.getLogger(__name__)

# Upper bound of the series facet: a picker with more entries is unusable and
# the GROUP BY result must stay small on a 100k-row log.
_SERIES_FACET_LIMIT = 500


@dataclass(frozen=True)
class ActivityFilter:
    """What GET /activity may narrow by. Empty fields do not filter."""

    event_type: str | None = None
    actions: tuple[str, ...] = ()
    # Actions NOT in this set also match (the "other" group catches names no
    # group lists, e.g. from a newer writer).
    include_unknown_besides: frozenset[str] | None = None
    series_id: int | None = None
    movie_id: int | None = None
    standalone_series_id: int | None = None
    instance_name: str | None = None
    triggers: tuple[str, ...] = ()
    status: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    text: str | None = None


def _like_pattern(text: str) -> str:
    escaped = text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class ActivityLogRepository:
    def insert(self, **fields) -> int:
        """Insert one row and commit; return its id. Rolls back and re-raises on error.

        ``details``/``params`` dicts are serialised here. Callers that must
        never fail (``services.action_log.record_action``) catch the error.
        """
        details = fields.pop("details", None)
        params = fields.pop("params", None)
        fields.setdefault("created_at", datetime.now(UTC))
        try:
            row = ActivityLog(
                details_json=json.dumps(details, default=str) if details else None,
                params_json=json.dumps(params, default=str) if params else None,
                **fields,
            )
            db.session.add(row)
            db.session.commit()
            return row.id
        except Exception:
            db.session.rollback()
            raise

    def get(self, row_id: int) -> ActivityLog | None:
        """One row, read fresh from the database."""
        row = db.session.get(ActivityLog, row_id)
        if row is not None:
            db.session.refresh(row)
        return row

    def mark_undone(self, row_id: int, at: datetime) -> bool:
        """Set ``undone_at`` unless it is set already; True when this call set it."""
        try:
            result = db.session.execute(
                sa.update(ActivityLog)
                .where(ActivityLog.id == row_id, ActivityLog.undone_at.is_(None))
                .values(undone_at=at)
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return result.rowcount == 1

    def pending(self, action: str) -> list[ActivityLog]:
        """Rows written before their action ran and never settled (a crash in between)."""
        return (
            db.session.query(ActivityLog)
            .filter(ActivityLog.action == action, ActivityLog.status == "pending")
            .order_by(ActivityLog.id)
            .all()
        )

    def settle(self, row_id: int, status: str | None) -> None:
        """Give a pending row its outcome; None deletes it, the action did not happen."""
        pending = (ActivityLog.id == row_id, ActivityLog.status == "pending")
        try:
            if status is None:
                db.session.execute(sa.delete(ActivityLog).where(*pending))
            else:
                db.session.execute(sa.update(ActivityLog).where(*pending).values(status=status))
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

    def later_change_exists(self, row: ActivityLog) -> bool:
        """A later, not reverted action on the same file than ``row``."""
        if not row.file_path:
            return False
        later = (
            db.session.query(ActivityLog.id)
            .filter(
                ActivityLog.file_path == row.file_path,
                ActivityLog.id > row.id,
                ActivityLog.undone_at.is_(None),
                ActivityLog.status != "failed",
                sa.func.coalesce(ActivityLog.action, "") != "undone",
            )
            .first()
        )
        return later is not None

    def _apply(self, query, f: ActivityFilter):
        if f.event_type:
            query = query.filter(ActivityLog.event_type == f.event_type)
        if f.actions:
            cond = ActivityLog.action.in_(f.actions)
            if f.include_unknown_besides is not None:
                cond = sa.or_(
                    cond,
                    ActivityLog.action.is_(None),
                    ActivityLog.action.not_in(f.include_unknown_besides),
                )
            query = query.filter(cond)
        if f.series_id is not None:
            query = query.filter(ActivityLog.series_id == f.series_id)
        if f.movie_id is not None:
            query = query.filter(ActivityLog.movie_id == f.movie_id)
        if f.standalone_series_id is not None:
            query = query.filter(ActivityLog.standalone_series_id == f.standalone_series_id)
        if f.instance_name is not None:
            query = query.filter(sa.func.coalesce(ActivityLog.instance_name, "") == f.instance_name)
        if f.triggers:
            query = query.filter(ActivityLog.triggered_by.in_(f.triggers))
        if f.status:
            query = query.filter(ActivityLog.status == f.status)
        if f.since is not None:
            query = query.filter(ActivityLog.created_at >= f.since)
        if f.until is not None:
            query = query.filter(ActivityLog.created_at < f.until)
        if f.text:
            pattern = _like_pattern(f.text)
            query = query.filter(
                sa.or_(
                    sa.func.lower(ActivityLog.subject_title).like(pattern, escape="\\"),
                    sa.func.lower(ActivityLog.file_path).like(pattern, escape="\\"),
                )
            )
        return query

    def find(self, f: ActivityFilter, page: int, per_page: int) -> tuple[list[ActivityLog], int]:
        """One page of matching rows, newest first, and the total count."""
        query = self._apply(db.session.query(ActivityLog), f)
        total = query.count()
        # ix_activity_log_created_at serves this order; id breaks ties.
        rows = (
            query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
            .all()
        )
        return rows, total

    def facets(self) -> dict:
        """Counts per action, trigger and series for the history filters."""
        actions = (
            db.session.query(ActivityLog.action, sa.func.count()).group_by(ActivityLog.action).all()
        )
        triggers = (
            db.session.query(ActivityLog.triggered_by, sa.func.count())
            .filter(ActivityLog.triggered_by.is_not(None))
            .group_by(ActivityLog.triggered_by)
            .all()
        )
        series = (
            db.session.query(
                ActivityLog.series_id,
                ActivityLog.instance_name,
                sa.func.max(ActivityLog.subject_title),
                sa.func.count(),
            )
            .filter(ActivityLog.series_id.is_not(None))
            .group_by(ActivityLog.series_id, ActivityLog.instance_name)
            .order_by(sa.func.count().desc())
            .limit(_SERIES_FACET_LIMIT)
            .all()
        )
        return {"actions": actions, "triggers": triggers, "series": series}

    def delete_older_than(self, cutoff: datetime, batch_size: int) -> int:
        """Delete rows created before ``cutoff`` in id batches; return the count.

        Batches keep each transaction short, so the first purge of a large,
        never-pruned log on PostgreSQL does not hold one long delete open.
        """
        deleted = 0
        while True:
            ids = [
                row[0]
                for row in db.session.query(ActivityLog.id)
                .filter(ActivityLog.created_at < cutoff)
                .order_by(ActivityLog.id)
                .limit(batch_size)
                .all()
            ]
            if not ids:
                db.session.commit()
                return deleted
            db.session.execute(sa.delete(ActivityLog).where(ActivityLog.id.in_(ids)))
            db.session.commit()
            deleted += len(ids)
