"""Statistics from the action log and the scheduler run history.

``get_action_stats`` counts ``activity_log`` per group, action and trigger
(docs/ACTION_LOG.md); ``get_job_stats`` summarises ``scheduler_job_runs``
per job, including the counts a run reported (``result_json``). Both group
in SQL, so the cost does not grow with the number of rows read into Python.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from services.action_log import ACTION_GROUPS, action_from_legacy, group_of
from services.scheduler.results import NON_ADDITIVE_KEYS, decode_job_result
from services.statistics_service import _range_start

logger = logging.getLogger(__name__)

UNKNOWN_TRIGGER = "unknown"
FAILED_ACTION_STATUSES = frozenset({"failed"})

# Old event types that name a group of their own.
_LEGACY_GROUP_OF_EVENT = {
    "translate": "translation",
    "extract": "extraction",
    "search": "scan",
    **{g: g for g in ACTION_GROUPS},
}

# scheduler_job_runs.status values that mean the job did not do its work.
_SKIPPED_RUN_STATUSES = frozenset({"skipped_overlap", "missed"})
_NEUTRAL_RUN_STATUSES = frozenset({"running"})


def _classify(action: str | None, event_type: str | None, status: str | None):
    """(action, group, legacy) for one row; rows without an action keep their old type."""
    if action:
        return action, group_of(action), False
    event_type = event_type or "other"
    mapped = action_from_legacy(event_type, status, None)
    if mapped != "other":
        return mapped, group_of(mapped), False
    return event_type, _LEGACY_GROUP_OF_EVENT.get(event_type, "other"), True


def _day(value) -> str | None:
    """The ISO day of a SQL ``date()`` result (str on SQLite, date on PostgreSQL)."""
    if value is None:
        return None
    if isinstance(value, datetime | date):
        return value.isoformat()[:10]
    return str(value)[:10]


def _day_range(first: str, last: str) -> list[str]:
    start = date.fromisoformat(first)
    end = date.fromisoformat(last)
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def _daily_series(per_day: dict[str, Counter], start: datetime | None) -> dict:
    if not per_day:
        return {"dates": [], "groups": {}}
    today = datetime.now(UTC).date().isoformat()
    first = start.date().isoformat() if start is not None else min(per_day)
    dates = _day_range(min(first, min(per_day)), max(today, max(per_day)))
    groups = sorted({g for counts in per_day.values() for g in counts})
    return {
        "dates": dates,
        "groups": {g: [per_day.get(d, Counter()).get(g, 0) for d in dates] for g in groups},
    }


def get_action_stats(range_key: str = "30d") -> dict:
    from db.models.activity import ActivityLog
    from extensions import db

    start = _range_start(range_key)
    day = func.date(ActivityLog.created_at)
    stmt = select(
        ActivityLog.action,
        ActivityLog.event_type,
        ActivityLog.status,
        ActivityLog.triggered_by,
        ActivityLog.job_id,
        day,
        func.count(),
    ).group_by(
        ActivityLog.action,
        ActivityLog.event_type,
        ActivityLog.status,
        ActivityLog.triggered_by,
        ActivityLog.job_id,
        day,
    )
    if start is not None:
        stmt = stmt.where(ActivityLog.created_at >= start)

    by_group: Counter[str] = Counter()
    by_trigger: Counter[str] = Counter()
    by_job: Counter[str] = Counter()
    per_day: dict[str, Counter] = defaultdict(Counter)
    actions: dict[str, dict] = {}
    total = failed = 0

    for action, event_type, status, trigger, job_id, row_day, count in db.session.execute(stmt):
        name, group, legacy = _classify(action, event_type, status)
        trigger = trigger or UNKNOWN_TRIGGER
        is_failed = status in FAILED_ACTION_STATUSES
        total += count
        failed += count if is_failed else 0
        by_group[group] += count
        by_trigger[trigger] += count
        if job_id:
            by_job[job_id] += count
        day_key = _day(row_day)
        if day_key:
            per_day[day_key][group] += count
        entry = actions.setdefault(
            name,
            {
                "action": name,
                "group": group,
                "legacy": legacy,
                "count": 0,
                "failed": 0,
                "triggers": Counter(),
            },
        )
        entry["count"] += count
        entry["failed"] += count if is_failed else 0
        entry["triggers"][trigger] += count

    by_action = sorted(actions.values(), key=lambda a: (-a["count"], a["action"]))
    for entry in by_action:
        entry["triggers"] = dict(entry["triggers"])

    return {
        "range": range_key,
        "total": total,
        "failed": failed,
        "by_group": dict(by_group),
        "by_action": by_action,
        "by_trigger": dict(by_trigger),
        "by_job": dict(by_job),
        "daily": _daily_series(per_day, start),
    }


def _run_outcome(status: str) -> str:
    if status == "ok":
        return "ok"
    if status in _SKIPPED_RUN_STATUSES:
        return "skipped"
    if status in _NEUTRAL_RUN_STATUSES:
        return "running"
    return "failed"


def _add_totals(totals: Counter, result: dict | None) -> None:
    for key, value in (result or {}).items():
        if key not in NON_ADDITIVE_KEYS and isinstance(value, int):
            totals[key] += value


def get_job_stats(range_key: str = "30d") -> dict:
    from db.models.scheduler import JobRun
    from extensions import db

    start = _range_start(range_key)

    counts_stmt = select(
        JobRun.job_id, JobRun.status, func.count(), func.avg(JobRun.duration_ms)
    ).group_by(JobRun.job_id, JobRun.status)
    results_stmt = select(
        JobRun.job_id, JobRun.status, JobRun.started_at, JobRun.result_json
    ).order_by(JobRun.started_at)
    if start is not None:
        counts_stmt = counts_stmt.where(JobRun.started_at >= start)
        results_stmt = results_stmt.where(JobRun.started_at >= start)

    jobs: dict[str, dict] = {}
    durations: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for job_id, status, count, avg_ms in db.session.execute(counts_stmt):
        job = jobs.setdefault(
            job_id,
            {
                "job_id": job_id,
                "runs": 0,
                "ok": 0,
                "failed": 0,
                "skipped": 0,
                "avg_duration_ms": 0,
                "last_started_at": None,
                "last_status": None,
                "last_result": None,
                "result_totals": Counter(),
            },
        )
        job["runs"] += count
        outcome = _run_outcome(status)
        if outcome in ("ok", "failed", "skipped"):
            job[outcome] += count
        if avg_ms is not None:
            durations[job_id].append((count, float(avg_ms)))

    # Only the columns needed, ordered so the last row per job is the newest.
    for job_id, status, started_at, raw in db.session.execute(results_stmt):
        job = jobs.get(job_id)
        if job is None:
            continue
        job["last_started_at"] = started_at.isoformat() if started_at else None
        job["last_status"] = status
        if status == "ok" and raw:
            result = decode_job_result(raw)
            if result is not None:
                job["last_result"] = result
                _add_totals(job["result_totals"], result)

    for job_id, job in jobs.items():
        weighted = durations.get(job_id) or []
        n = sum(c for c, _ in weighted)
        job["avg_duration_ms"] = round(sum(c * avg for c, avg in weighted) / n) if n else 0
        job["result_totals"] = dict(job["result_totals"])

    ordered = sorted(jobs.values(), key=lambda j: (-j["runs"], j["job_id"]))
    return {"range": range_key, "jobs": ordered}
