"""Undo an action-log entry: POST /api/v1/activity/<id>/undo (docs/ACTION_LOG.md).

Refuses an entry without undo, one already undone or being undone, and one
whose deadline passed; otherwise the planner of its ``undo_kind``
(``services.action_undo_kinds``) checks and reverts it. A revert either
happens whole or leaves everything as it was. Afterwards the entry gets
``undone_at`` and a new ``undone`` entry points back at it.

Reverts that rewrite a video run on the shared background pool, like the
forward remux: the request answers 202 with a handle, ``GET /system/running``
lists the run, and ``job_state(handle)`` reports how it ended. All of this is
process memory, as the other background runs are (one gunicorn worker).
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from services.action_undo_kinds import PLANNERS, UndoPlan, UndoRefusedError
from services.background_tasks import submit_background

logger = logging.getLogger(__name__)

_MAX_FINISHED_JOBS = 50

_lock = threading.Lock()
_in_flight: set[int] = set()
_jobs: dict[str, dict] = {}


@dataclass(frozen=True)
class _Row:
    """What the undo needs of a row, detached from the request's DB session."""

    id: int
    action: str | None
    undo_kind: str | None
    undo_ref: str | None
    undo_expires_at: datetime | None
    undone_at: datetime | None
    file_path: str | None
    created_at: datetime
    details_json: str | None
    language: str | None
    series_id: int | None
    movie_id: int | None
    episode_id: int | None
    standalone_series_id: int | None
    standalone_movie_id: int | None
    instance_name: str | None
    subject_title: str | None
    status: str | None


def _settle_leftovers() -> None:
    """What a crash left half done is finished or taken back before anyone judges it."""
    from services.sidecar_move import settle_pending_moves
    from utils.atomic_write import recover_interrupted_moves

    recover_interrupted_moves()
    settle_pending_moves()


def _load(row_id: int) -> _Row:
    from db.repositories.activity import ActivityLogRepository

    row = ActivityLogRepository().get(row_id)
    if row is None:
        raise UndoRefusedError("not_found")
    return _Row(**{name: getattr(row, name) for name in _Row.__dataclass_fields__})


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _check_entry(row: _Row) -> None:
    if not row.undo_kind or row.undo_kind not in PLANNERS:
        raise UndoRefusedError("not_undoable")
    if row.undone_at is not None:
        raise UndoRefusedError("already_undone")
    if row.status == "pending":
        raise UndoRefusedError("busy")  # the action itself still runs
    if row.undo_expires_at is not None and _aware(row.undo_expires_at) <= datetime.now(UTC):
        raise UndoRefusedError("expired")


def _plan(row: _Row) -> UndoPlan:
    _check_entry(row)
    return PLANNERS[row.undo_kind](row)


def _entry(row_id: int) -> dict | None:
    from db.repositories.activity import ActivityLogRepository
    from services.action_log_query import serialize

    row = ActivityLogRepository().get(row_id)
    return serialize(row) if row is not None else None


def _finish(row: _Row) -> int | None:
    """Mark ``row`` undone and record the ``undone`` entry; its id."""
    from db.repositories.activity import ActivityLogRepository
    from services.action_log import record_action

    if not ActivityLogRepository().mark_undone(row.id, datetime.now(UTC)):
        logger.warning("undo %d: entry was marked undone meanwhile", row.id)
    return record_action(
        "undone",
        trigger="manual",
        file_path=row.file_path,
        series_id=row.series_id,
        movie_id=row.movie_id,
        episode_id=row.episode_id,
        standalone_series_id=row.standalone_series_id,
        standalone_movie_id=row.standalone_movie_id,
        instance_name=row.instance_name,
        subject_title=row.subject_title,
        language=row.language,
        params={"action_id": row.id, "undone_action": row.action},
        details={"undo_kind": row.undo_kind, "undo_ref": row.undo_ref},
    )


def preflight(row_id: int) -> dict:
    """Whether the entry can be undone now, without changing anything."""
    _settle_leftovers()
    try:
        row = _load(row_id)
        with _lock:
            if row_id in _in_flight:
                raise UndoRefusedError("undo_in_progress")
        plan = _plan(row)
    except UndoRefusedError as refused:
        return {"available": False, "code": refused.code, "message": refused.message}
    return {
        "available": True,
        "background": plan.background,
        "estimate_minutes": plan.estimate_minutes,
    }


def _claim(row_id: int) -> None:
    with _lock:
        if row_id in _in_flight:
            raise UndoRefusedError("undo_in_progress")
        _in_flight.add(row_id)


def _release(row_id: int) -> None:
    with _lock:
        _in_flight.discard(row_id)


def _run(plan: UndoPlan, row: _Row) -> int | None:
    try:
        plan.run()
    except UndoRefusedError:
        raise
    except Exception as exc:
        logger.exception("undo %d: unexpected failure", row.id)
        raise UndoRefusedError("restore_failed") from exc
    undone_id = _finish(row)
    if plan.after is not None:
        plan.after()
    return undone_id


def undo(row_id: int, app) -> tuple[int, dict]:
    """Undo one entry. Returns (HTTP status, body); raises ``UndoRefusedError``."""
    _settle_leftovers()
    row = _load(row_id)
    _check_entry(row)
    _claim(row_id)
    try:
        plan = _plan(row)
        if plan.background:
            handle = _start_job(app, plan, row)
            return 202, {
                "status": "running",
                "handle": handle,
                "estimate_minutes": plan.estimate_minutes,
                "entry": _entry(row_id),
            }
        undone_id = _run(plan, row)
    except BaseException:
        _release(row_id)
        raise
    _release(row_id)
    return 200, {"status": "undone", "entry": _entry(row_id), "undone_entry_id": undone_id}


# ── background runs ──────────────────────────────────────────────────────────


def _prune_jobs() -> None:
    finished = [h for h, j in _jobs.items() if j["status"] != "running"]
    for handle in finished[: max(0, len(finished) - _MAX_FINISHED_JOBS)]:
        del _jobs[handle]


def _start_job(app, plan: UndoPlan, row: _Row) -> str:
    handle = uuid.uuid4().hex
    with _lock:
        _prune_jobs()
        _jobs[handle] = {
            "handle": handle,
            "action_id": row.id,
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "finished_at": None,
            "estimate_minutes": plan.estimate_minutes,
            "code": None,
            "message": None,
            "undone_entry_id": None,
        }

    def job() -> None:
        with app.app_context():
            outcome: dict = {"status": "done"}
            try:
                outcome["undone_entry_id"] = _run(plan, row)
            except UndoRefusedError as refused:
                outcome = {"status": "failed", "code": refused.code, "message": refused.message}
            except BaseException:
                logger.exception("undo %d: background run crashed", row.id)
                outcome = {
                    "status": "failed",
                    "code": "restore_failed",
                    "message": UndoRefusedError("restore_failed").message,
                }
            finally:
                _release(row.id)
            with _lock:
                _jobs[handle].update(outcome, finished_at=datetime.now(UTC).isoformat())

    submit_background(job)
    return handle


def job_state(handle: str) -> dict | None:
    """How a background undo stands; with the entry once it has ended."""
    with _lock:
        state = dict(_jobs[handle]) if handle in _jobs else None
    if state is not None and state["status"] != "running":
        state["entry"] = _entry(state["action_id"])
    return state


def running_jobs() -> list[dict]:
    """Background undos still running, for GET /system/running."""
    with _lock:
        return [dict(j) for j in _jobs.values() if j["status"] == "running"]
