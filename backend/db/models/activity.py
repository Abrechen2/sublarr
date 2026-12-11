"""ActivityLog ORM model — the central action log (docs/ACTION_LOG.md).

One row per thing Sublarr did, automatic or manual. ``event_type`` is the
coarse legacy group (download/extract/delete/scan/search/translate plus the
newer groups), ``action`` the fine-grained name from
``services.action_log.ACTIONS``. Write rows through
``services.action_log.record_action``; ``db.activity.log_activity`` remains
as a thin compatible wrapper for older writers.
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from extensions import db

EVENT_DOWNLOAD = "download"
EVENT_EXTRACT = "extract"
EVENT_DELETE = "delete"
EVENT_SCAN = "scan"
EVENT_SEARCH = "search"
EVENT_TRANSLATE = "translate"


class ActivityLog(db.Model):
    """Unified log of subtitle-related operations."""

    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="success")
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # ── Action log (migration al1_action_log) ───────────────────────────────
    # All nullable: rows from before the migration carry only ``action``
    # (backfilled) and keep NULL elsewhere.
    action: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # schedule / manual / webhook / automation; NULL = not known.
    # Same name as scheduler_job_runs.triggered_by ("trigger" is an SQL keyword).
    triggered_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Scheduler job that ran this (JobSpec id) and, once scheduler_job_runs
    # rows exist while a run is in flight, its row id. No FK: job runs are
    # purged on their own, shorter retention.
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The subject, with the same id vocabulary as wanted_items.
    series_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    movie_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    standalone_series_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    standalone_movie_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Sonarr/Radarr ids repeat across instances (Forgejo #69).
    instance_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    subject_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # i18n: the UI renders history.summary.<summary_key> with params.
    summary_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    params_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Undo contract (docs/ACTION_LOG.md): kind names the mechanism, ref what
    # it needs; undone_at is set once the action was reverted.
    undo_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    undo_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    undo_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The two indexes dropped in h1i2j3k4l5m6 (0 scans back then) are back
    # under new names: the history view now filters by action and series and
    # the retention job deletes by created_at.
    __table_args__ = (
        Index("ix_activity_log_created_at", "created_at"),
        Index("ix_activity_log_action_created", "action", "created_at"),
        Index("ix_activity_log_series", "series_id"),
    )
