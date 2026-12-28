"""Audit-row writer for sync_job_runs (Plan B7). Never raises."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


def _record_metrics(engine: str, status: str, offset_ms: int | None, duration_ms: int) -> None:
    """Bump Prometheus counters/histograms alongside the audit row. Never raises.

    Local import keeps the module loadable when ``prometheus_client`` is
    missing (rare but possible in stripped test envs).
    """
    try:
        from monitoring.metrics import (
            sync_jobs_duration_seconds,
            sync_jobs_offset_ms,
            sync_jobs_total,
        )

        sync_jobs_total.labels(engine=engine, status=status).inc()
        sync_jobs_duration_seconds.labels(engine=engine).observe(duration_ms / 1000.0)
        if status == "ok" and offset_ms is not None:
            sync_jobs_offset_ms.labels(engine=engine).observe(abs(offset_ms))
    except Exception as exc:  # pragma: no cover — defensive
        logger.debug("sync metrics record failed: %s", exc)


def write_sync_job_run(
    engine: str,
    status: str,
    offset_ms: int | None,
    duration_ms: int,
    subtitle_path: str,
    video_path: str,
    reason: str = "",
    *,
    backup_path: str | None = None,
) -> None:
    """Insert one audit row into sync_job_runs + bump Prometheus metrics. Never raises."""
    _record_metrics(engine, status, offset_ms, duration_ms)
    try:
        from db.models.core import SyncJobRun
        from extensions import db

        row = SyncJobRun(
            engine=engine,
            status=status,
            offset_ms=offset_ms,
            duration_ms=duration_ms,
            subtitle_path=subtitle_path,
            video_path=video_path,
            reason=(reason[:64] if reason else None),
            created_at=datetime.now(UTC),
        )
        db.session.add(row)
        db.session.commit()
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("sync_job_runs audit write failed: %s", exc)
    if status == "ok":
        _record_synced(engine, offset_ms, subtitle_path, video_path, backup_path)


def _record_synced(
    engine: str, offset_ms: int | None, subtitle_path: str, video_path: str, backup_path: str | None
) -> None:
    """Action-log row for an accepted sync: the sidecar was rewritten in place.

    Every sync path (orchestrator, legacy ffsubsync/alass calls, auto-sync in
    the automation drain) ends in exactly one ``ok`` audit row, so this is the
    one place that records it. Rejected and failed attempts change nothing on
    disk and stay in ``sync_job_runs`` only.
    """
    from services.action_log_undo import record_sidecar_change

    try:
        from subtitle_filename import find_existing_bak

        # Legacy callers can report only the original. A modern writer
        # supplies the exact version, even if a newer sync has since run.
        bak = backup_path or find_existing_bak(subtitle_path)
    except Exception:  # noqa: BLE001 — the row is still worth writing without undo
        bak = None
    params = {"engine": engine}
    if offset_ms is not None:
        params["offset_ms"] = offset_ms
    record_sidecar_change(
        "synced",
        subtitle_path,
        bak,
        summary_key="synced_offset" if offset_ms is not None else "synced",
        params=params,
        details={"video_path": video_path},
    )
