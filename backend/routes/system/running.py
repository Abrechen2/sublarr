"""Every background run that is active right now, for the status bar.

All of it is process memory (one gunicorn worker) except the translation jobs.
A scheduler job that only starts one of the passes below shows up once, as the
pass, because its tick has returned by then.
"""

import logging

from flask import jsonify

from routes.system import bp

logger = logging.getLogger(__name__)


# Who started a run: a person ("manual"), the scheduler ("auto"), or None
# where the source does not record it.
TRIGGER_MANUAL = "manual"
TRIGGER_AUTO = "auto"


def _task(
    task_id: str, *, done=None, total=None, started_at=None, dry_run=False, trigger=None
) -> dict:
    """``total`` is None while the size of the run is not known."""
    return {
        "id": task_id,
        "done": done if total else None,
        "total": total or None,
        "started_at": started_at,
        "dry_run": bool(dry_run),
        "trigger": trigger,
    }


def _repair_jobs():
    from services import audio_cleanup, audit_jobs, embedded_sweep_job
    from services.repair import job as repair_job

    states = [
        ("stream_sweep", embedded_sweep_job.get_state()),
        ("audio_cleanup", audio_cleanup.get_state()),
        ("subtitle_repair", repair_job.get_state()),
    ]
    states += [
        (audit.name, audit.progress())
        for audit in (
            audit_jobs.duplicate_dialogue,
            audit_jobs.language_agreement,
            audit_jobs.sign_cues,
        )
    ]
    for task_id, state in states:
        if state.get("running"):
            yield _task(
                task_id,
                done=state.get("done"),
                total=state.get("total"),
                started_at=state.get("started_at"),
                dry_run=state.get("dry_run", False),
            )


def _batches():
    from routes.batch_state import (
        _batch_extract_state,
        _batch_probe_state,
        batch_state,
        wanted_batch_state,
    )
    from routes.cleanup import _orphan_state, _scan_state
    from services import mt_pending_approval

    approval = mt_pending_approval.batch_state()
    for task_id, state, done_key in (
        ("batch_search", wanted_batch_state, "processed"),
        ("batch_extract", _batch_extract_state, "processed"),
        ("batch_probe", _batch_probe_state, "processed"),
        ("batch_translate", batch_state, "processed"),
        ("mt_approval", approval, "done"),
        ("dedup_scan", _scan_state, "progress"),
        ("orphan_scan", _orphan_state, "progress"),
    ):
        if state.get("running"):
            yield _task(
                task_id,
                done=state.get(done_key),
                total=state.get("total"),
                trigger=TRIGGER_MANUAL,
            )
    yield from _series_extracts()


def _series_extracts():
    """Series whose embedded tracks are being extracted, summed into one run."""
    from routes.batch_state import series_extract_lock, series_extract_runs

    with series_extract_lock:
        runs = [dict(r) for r in series_extract_runs.values()]
    if runs:
        yield _task(
            "series_extract",
            done=sum(r["processed"] for r in runs),
            total=sum(r["total"] for r in runs),
            trigger=TRIGGER_MANUAL,
        )


def _scheduler_jobs():
    from services.scheduler.ticks import active_runs

    for job_id, started_at in active_runs().items():
        yield _task(job_id, started_at=started_at.isoformat(), trigger=TRIGGER_AUTO)


def _scanner():
    from services.wanted_scanner import get_scanner

    scanner = get_scanner()
    # Manual and startup runs; a scheduled one is already listed as its job.
    if scanner.is_scanning:
        yield _task("wanted_scanner")
    if scanner.is_searching:
        yield _task("wanted_search")


def _live_details(rows):
    from services.activity_subject import subjects_for

    subjects = subjects_for(r.get("path") for r in rows)
    return [
        {
            **subjects[r["path"]],
            **{
                k: r[k]
                for k in (
                    "source",
                    "target",
                    "stage",
                    "provider",
                    "backend",
                    "model",
                    "done",
                    "total",
                )
                if r.get(k) is not None
            },
        }
        for r in rows
        if r.get("path") in subjects
    ]


def _search_details():
    from services.live_activity import snapshot

    rows = snapshot("wanted_search")
    if rows:
        yield {**_task("wanted_search"), "items": _live_details(rows)}


def _translations():
    from db.jobs import get_jobs
    from services.live_activity import snapshot

    page = get_jobs(page=1, per_page=200, status="running")
    total = int(page.get("total", 0))
    if total:
        live = {r["job_id"]: r for r in snapshot("translation")}
        rows = [live.get(j["id"], {"path": j.get("file_path")}) for j in page.get("data", [])]
        yield {**_task("translation", done=0, total=total), "items": _live_details(rows)}


def _whisper():
    from routes.whisper import _queue

    if _queue is None:
        return
    active = [
        j for j in _queue.get_all_jobs() if j.status in ("extracting", "transcribing", "saving")
    ]
    if active:
        yield _task("whisper", done=0, total=len(active))


def _undos():
    from services.action_undo import running_jobs

    jobs = running_jobs()
    if jobs:
        started = min(j["started_at"] for j in jobs)
        yield _task("action_undo", done=0, total=len(jobs), started_at=started)


@bp.route("/system/running", methods=["GET"])
def running_tasks():
    """List the active background runs.
    ---
    get:
      tags:
        - System
      summary: Background runs that are active right now
      responses:
        200:
          description: '{"tasks": [{"id", "done", "total", "started_at", "dry_run"}]}'
    """
    tasks: dict[str, dict] = {}
    partial = False
    for source in (
        _scheduler_jobs,
        _repair_jobs,
        _batches,
        _scanner,
        _search_details,
        _translations,
        _whisper,
        _undos,
    ):
        try:
            for task in source():
                current = tasks.setdefault(task["id"], task)
                if task.get("items"):
                    current["items"] = task["items"]
        except Exception:  # noqa: BLE001 — one broken source must not hide the others
            partial = True
            logger.warning("running tasks: %s failed", source.__name__, exc_info=True)
    return jsonify({"tasks": list(tasks.values()), "partial": partial}), 200
