"""Jobs and daily stats repository using SQLAlchemy ORM.

Replaces the raw sqlite3 queries in db/jobs.py with SQLAlchemy ORM operations.
Return types match the existing functions exactly.
"""

import json
import logging
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import bindparam, delete, func, select, union_all, update
from sqlalchemy.exc import IntegrityError

from db.models.core import DailyStats, Job, WantedItem
from db.models.providers import SubtitleDownload
from db.repositories.base import BaseRepository

# Label the series track extraction gave its rows while it still wrote jobs.
LEGACY_EXTRACT_JOB_PREFIX = "batch-extract: "

logger = logging.getLogger(__name__)


def _finished_jobs_query():
    # A global top N can contain at most N rows of each status. With a
    # single IN predicate the planner can choose the status-only index and
    # sort the entire history. Read three bounded index ranges first.
    limit = bindparam("history_size")
    order = (func.coalesce(Job.completed_at, Job.created_at).desc(), Job.id.desc())

    def newest_ids(status: str):
        top = (
            select(Job.id)
            .where(Job.status == status, Job.file_path.notlike(f"{LEGACY_EXTRACT_JOB_PREFIX}%"))
            .order_by(*order)
            .limit(limit)
            .subquery()
        )
        return select(top.c.id)

    ids = union_all(*(newest_ids(status) for status in ("completed", "failed", "cancelled")))
    return select(Job).where(Job.id.in_(ids)).order_by(*order).limit(limit)


# Reuse only the SQL expression. Each poll runs in its own current session.
_FINISHED_JOBS_QUERY = _finished_jobs_query()


class JobRepository(BaseRepository):
    """Repository for jobs and daily_stats table operations."""

    # ---- Job CRUD ----

    def create_job(self, file_path: str, force: bool = False, arr_context: dict = None) -> dict:
        """Create a new translation job in the database."""
        job_id = str(uuid.uuid4())[:8]
        now = self._now()
        context_json = json.dumps(arr_context) if arr_context else ""

        job = Job(
            id=job_id,
            file_path=file_path,
            status="queued",
            force=int(force),
            bazarr_context_json=context_json,
            created_at=now,
            completed_at=None,
        )
        self.session.add(job)
        self._commit()

        return {
            "id": job_id,
            "file_path": file_path,
            "status": "queued",
            "force": force,
            "arr_context": arr_context,
            "created_at": now.isoformat(),
            "completed_at": None,
            "result": None,
            "error": None,
        }

    def update_job(self, job_id: str, status: str, result: dict = None, error: str = None):
        """Update a job's status and result."""
        now = self._now() if status in ("completed", "failed") else None
        stats_json = json.dumps(result.get("stats", {})) if result else "{}"
        output_path = result.get("output_path", "") if result else ""
        source_format = ""
        config_hash = ""
        if result and result.get("stats"):
            source_format = result["stats"].get("format", "")
            config_hash = result["stats"].get("config_hash", "")

        job = self.session.get(Job, job_id)
        if job:
            job.status = status
            job.stats_json = stats_json
            job.output_path = output_path
            job.source_format = source_format
            job.error = error or ""
            job.completed_at = now
            job.config_hash = config_hash
            self._commit()

    def get_job(self, job_id: str) -> dict | None:
        """Get a job by ID."""
        job = self.session.get(Job, job_id)
        if not job:
            return None
        return self._row_to_job(job)

    def get_jobs(self, page: int = 1, per_page: int = 50, status: str = None) -> dict:
        """Get paginated job list."""
        page = max(1, page)
        per_page = max(1, min(200, per_page))
        offset = (page - 1) * per_page

        # Count query
        count_stmt = select(func.count()).select_from(Job)
        if status:
            count_stmt = count_stmt.where(Job.status == status)
        count = self.session.execute(count_stmt).scalar()

        # Data query
        data_stmt = select(Job).order_by(Job.created_at.desc()).limit(per_page).offset(offset)
        if status:
            data_stmt = data_stmt.where(Job.status == status)
        rows = self.session.execute(data_stmt).scalars().all()

        total_pages = max(1, (count + per_page - 1) // per_page)
        return {
            "data": [self._row_to_job(r) for r in rows],
            "page": page,
            "per_page": per_page,
            "total": count,
            "total_pages": total_pages,
        }

    def get_recent_jobs(self, limit: int = 10) -> list:
        """Get recent jobs ordered by created_at DESC."""
        stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
        rows = self.session.execute(stmt).scalars().all()
        return [self._row_to_job(r) for r in rows]

    def get_queued_jobs(self, limit: int = 20) -> tuple[int, list]:
        """Queued jobs, oldest first (the order they run). Returns (total, rows)."""
        total = self.session.execute(
            select(func.count()).select_from(Job).where(Job.status == "queued")
        ).scalar()
        stmt = (
            select(Job)
            .where(Job.status == "queued")
            .order_by(Job.created_at.asc())
            .limit(max(0, limit))
        )
        rows = self.session.execute(stmt).scalars().all()
        return int(total or 0), [self._row_to_job(r) for r in rows]

    def get_finished_jobs(self, limit: int = 20) -> list:
        """Completed, failed and cancelled translation jobs, newest first.

        Skips the rows the series track extraction wrote before it stopped
        using this table (``file_path`` "batch-extract: ..."): not translations.
        """
        if limit <= 0:
            return []
        rows = self.session.execute(_FINISHED_JOBS_QUERY, {"history_size": limit}).scalars().all()
        return [self._row_to_job(r) for r in rows]

    def get_pending_job_count(self) -> int:
        """Get count of queued/running jobs."""
        stmt = select(func.count()).select_from(Job).where(Job.status.in_(["queued", "running"]))
        return self.session.execute(stmt).scalar()

    def delete_job(self, job_id: str) -> bool:
        """Delete a job by ID."""
        job = self.session.get(Job, job_id)
        if not job:
            return False
        self.session.delete(job)
        self._commit()
        return True

    def delete_old_jobs(self, days: int) -> int:
        """Delete jobs older than N days. Returns count deleted."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stmt = delete(Job).where(Job.created_at < cutoff)
        result = self.session.execute(stmt)
        self._commit()
        return result.rowcount

    def cancel_job(self, job_id: str) -> bool:
        """Race-safe soft-cancel of a single queued job.

        Issues a conditional UPDATE so a job that transitioned to running
        between the caller's read and this write is never cancelled.
        Returns True if the job was queued and is now cancelled.
        """
        stmt = (
            update(Job)
            .where(Job.id == job_id, Job.status == "queued")
            .values(status="cancelled", completed_at=self._now())
        )
        result = self.session.execute(stmt)
        self._commit()
        return result.rowcount > 0

    def cancel_queued_jobs(self) -> int:
        """Mark all queued translation jobs as cancelled. Returns count of cancelled jobs."""
        stmt = update(Job).where(Job.status == "queued").values(status="cancelled")
        result = self.session.execute(stmt)
        self._commit()
        return result.rowcount

    def get_outdated_jobs_count(self, current_hash: str) -> int:
        """Get count of completed jobs with a different config hash."""
        stmt = (
            select(func.count())
            .select_from(Job)
            .where(
                Job.status == "completed",
                Job.config_hash != "",
                Job.config_hash != current_hash,
            )
        )
        return self.session.execute(stmt).scalar()

    def get_outdated_jobs(self, current_hash: str, limit: int = 100) -> list:
        """Get completed jobs with a different config hash."""
        stmt = (
            select(Job)
            .where(
                Job.status == "completed",
                Job.config_hash != "",
                Job.config_hash != current_hash,
            )
            .order_by(Job.completed_at.desc())
            .limit(limit)
        )
        rows = self.session.execute(stmt).scalars().all()
        return [self._row_to_job(r) for r in rows]

    # ---- Daily Stats ----

    def record_daily_stats(
        self, success: bool, skipped: bool = False, fmt: str = "", source: str = ""
    ):
        """Record a translation result in daily stats (upsert with JSON merge).

        Concurrency-safe: parallel search/translation workers can both see no row
        for today and race two INSERTs into the same ``date`` primary key. On
        Postgres that raises a UniqueViolation; SQLite serialises so it rarely
        surfaces in dev (it was caught on the Postgres RC server). On conflict we
        roll back and retry as an UPDATE against the row the winning worker just
        committed — no double count, since the loser's INSERT is discarded.
        """

        def _apply(row: DailyStats) -> None:
            by_format = json.loads(row.by_format_json or "{}")
            by_source = json.loads(row.by_source_json or "{}")
            if success and not skipped:
                row.translated = (row.translated or 0) + 1
                if fmt:
                    by_format[fmt] = by_format.get(fmt, 0) + 1
                if source:
                    by_source[source] = by_source.get(source, 0) + 1
            elif success and skipped:
                row.skipped = (row.skipped or 0) + 1
            else:
                row.failed = (row.failed or 0) + 1
            row.by_format_json = json.dumps(by_format)
            row.by_source_json = json.dumps(by_source)

        today = date.today().isoformat()
        for _attempt in range(3):
            existing = self.session.get(DailyStats, today)
            if existing is None:
                existing = DailyStats(
                    date=today,
                    translated=0,
                    failed=0,
                    skipped=0,
                    by_format_json="{}",
                    by_source_json="{}",
                )
                self.session.add(existing)
            _apply(existing)
            try:
                self._commit()
                return
            except IntegrityError:
                # Another worker inserted today's row first — discard our INSERT
                # and retry; session.get will now find the committed row.
                self.session.rollback()
                self.session.expire_all()
        logger.warning("record_daily_stats: gave up after write contention on %s", today)

    def get_daily_stats(self, days: int = 30) -> list:
        """Get last N days of daily stats."""
        stmt = select(DailyStats).order_by(DailyStats.date.desc()).limit(days)
        rows = self.session.execute(stmt).scalars().all()
        return [self._to_dict(r) for r in rows]

    def get_stats_summary(self) -> dict:
        """Get aggregated stats summary (last 30 days)."""
        stmt = select(DailyStats).order_by(DailyStats.date.desc()).limit(30)
        rows = self.session.execute(stmt).scalars().all()

        total_translated = 0
        total_failed = 0
        total_skipped = 0
        by_format_total = {}
        by_source_total = {}
        daily = []

        for row in rows:
            total_translated += row.translated or 0
            total_failed += row.failed or 0
            total_skipped += row.skipped or 0

            by_format = json.loads(row.by_format_json or "{}")
            for k, v in by_format.items():
                by_format_total[k] = by_format_total.get(k, 0) + v

            by_source = json.loads(row.by_source_json or "{}")
            for k, v in by_source.items():
                by_source_total[k] = by_source_total.get(k, 0) + v

            daily.append(
                {
                    "date": row.date,
                    "translated": row.translated or 0,
                    "failed": row.failed or 0,
                    "skipped": row.skipped or 0,
                }
            )

        # Today's stats
        today_row = self.session.get(DailyStats, date.today().isoformat())
        today_translated = today_row.translated if today_row else 0

        total_subtitles = (
            self.session.execute(select(func.count()).select_from(SubtitleDownload)).scalar() or 0
        )
        avg_score_raw = self.session.execute(
            select(func.avg(SubtitleDownload.score)).select_from(SubtitleDownload)
        ).scalar()
        average_score = round(float(avg_score_raw), 1) if avg_score_raw is not None else None
        low_score_count = (
            self.session.execute(
                select(func.count())
                .select_from(WantedItem)
                .where(WantedItem.upgrade_candidate == 1, WantedItem.status != "ignored")
            ).scalar()
            or 0
        )

        # Dashboard StatusStripe + MetricsRow read these. The legacy summary
        # only exposed translation counts (today_translated etc.), so the
        # subtitle-side widgets stayed at "—" and "+0" even on busy installs.
        today_start = datetime.combine(date.today(), datetime.min.time(), tzinfo=UTC)
        downloads_today = (
            self.session.execute(
                select(func.count())
                .select_from(SubtitleDownload)
                .where(SubtitleDownload.downloaded_at >= today_start)
            ).scalar()
            or 0
        )
        attempts_30d = total_translated + total_failed
        success_rate = round(total_translated * 100 / attempts_30d, 1) if attempts_30d > 0 else None

        return {
            "total_translated": total_translated,
            "total_failed": total_failed,
            "total_skipped": total_skipped,
            "today_translated": today_translated,
            "by_format": by_format_total,
            "by_source": by_source_total,
            "daily": daily,
            "total_subtitles": total_subtitles,
            "downloads_today": downloads_today,
            "success_rate": success_rate,
            "average_score": average_score,
            "low_score_count": low_score_count,
        }

    # ---- Helpers ----

    def _row_to_job(self, job: Job) -> dict:
        """Convert a Job model to a dict matching existing format."""
        d = self._to_dict(job)
        if not d:
            return {}

        # Parse JSON fields (pop to avoid KeyError if column missing in legacy DB)
        stats_raw = d.pop("stats_json", None)
        if stats_raw:
            try:
                d["stats"] = json.loads(stats_raw)
            except json.JSONDecodeError:
                d["stats"] = {}
        else:
            d["stats"] = {}

        context_raw = d.pop("bazarr_context_json", None)
        if context_raw:
            try:
                d["arr_context"] = json.loads(context_raw)
            except json.JSONDecodeError:
                d["arr_context"] = None
        else:
            d["arr_context"] = None

        d["force"] = bool(d.get("force", 0))
        return d
