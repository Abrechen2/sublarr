"""What is waiting to run, for the Activity page's "Now" tab.

``GET /system/running`` lists what runs this second; this lists what comes
next: the subtitle automation queue (extract, translate, sync, track cleanup),
queued translation jobs and what is left of the in-memory batch runs.
"""

import logging

from flask import jsonify, request

from routes.system import bp

logger = logging.getLogger(__name__)

WAITING_DEFAULT_LIMIT = 20
WAITING_MAX_LIMIT = 100


def _automation(limit: int) -> dict:
    from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository
    from services.activity_subject import subjects_for
    from utils.media_title import file_name_of, title_from_path

    total, rows = SubtitleAutomationQueueRepository().list_waiting(limit)
    subjects = subjects_for(row["file_path"] for row in rows)
    items = [
        {
            "id": row["id"],
            "task_type": row["task_type"],
            "title": title_from_path(row["file_path"]),
            "file_name": file_name_of(row["file_path"]),
            **subjects[row["file_path"]],
            "error": row.get("last_error"),
            "target_language": row["target_language"],
            "source_language": row.get("source_language"),
            "state": row["state"],
            "attempt_count": row.get("attempt_count") or 0,
            "next_retry_at": row.get("next_retry_at"),
            "created_at": row.get("created_at"),
        }
        for row in rows
    ]
    return {"total": total, "items": items}


def _translations(limit: int) -> dict:
    from db.jobs import get_queued_jobs
    from services.activity_subject import subjects_for
    from utils.media_title import file_name_of, title_from_path

    total, jobs = get_queued_jobs(limit)
    subjects = subjects_for(job.get("file_path", "") for job in jobs)
    items = [
        {
            "id": job["id"],
            "title": title_from_path(job.get("file_path", "")),
            "file_name": file_name_of(job.get("file_path", "")),
            **subjects[job.get("file_path", "")],
            "created_at": job.get("created_at"),
        }
        for job in jobs
    ]
    return {"total": total, "items": items}


def _batches() -> list[dict]:
    from routes.batch_state import (
        _batch_extract_state,
        _batch_probe_state,
        batch_state,
        wanted_batch_state,
    )

    left = []
    for batch_id, state in (
        ("batch_search", wanted_batch_state),
        ("batch_extract", _batch_extract_state),
        ("batch_probe", _batch_probe_state),
        ("batch_translate", batch_state),
    ):
        total = int(state.get("total") or 0)
        remaining = total - int(state.get("processed") or 0)
        if state.get("running") and remaining > 0:
            left.append({"id": batch_id, "remaining": remaining, "total": total})
    return left


@bp.route("/system/waiting", methods=["GET"])
def waiting_tasks():
    """List the work that is queued and not running yet.
    ---
    get:
      tags:
        - System
      summary: Work that waits to run
      parameters:
        - in: query
          name: limit
          schema:
            type: integer
            default: 20
            maximum: 100
          description: Items per list; the totals are not capped
      responses:
        200:
          description: '{"automation": {"total", "items"}, "translations": {"total",
            "items"}, "batches": [{"id", "remaining", "total"}]}'
    """
    limit = min(
        max(request.args.get("limit", WAITING_DEFAULT_LIMIT, type=int) or 0, 1),
        WAITING_MAX_LIMIT,
    )
    empty = {"total": 0, "items": []}
    body: dict = {"automation": empty, "translations": empty, "batches": []}
    for key, read in (
        ("automation", lambda: _automation(limit)),
        ("translations", lambda: _translations(limit)),
        ("batches", _batches),
    ):
        try:
            body[key] = read()
        except Exception:  # noqa: BLE001 — one broken source must not hide the others
            body["partial"] = True
            logger.warning("waiting tasks: %s failed", key, exc_info=True)
    return jsonify(body), 200
