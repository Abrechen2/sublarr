"""The stream sweep as a background job: batched, throttled, resumable, observable.

One run at a time (two would race on the same files). A real run saves its cursor
after every batch; ``resume`` continues behind it when scope and flags are the same.
``limit`` caps one run, counted behind the cursor: a run that stops at its limit (or
is cancelled) is not finished, reports how many videos remain, and the next resume
goes on from there. Only a run that reached the end of the list starts over.
Running again after a restart is harmless anyway: videos that are done plan to nothing.
A dry run never touches a file and never moves the cursor; with ``resume`` it looks at
the videos the next real run would take.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from services import embedded_sweep as sweep

logger = logging.getLogger(__name__)

STATE_KEY = "embedded_sweep_state"
BATCH_SIZE = 10
#: Pause between two videos, so a library-wide run does not saturate the disks.
THROTTLE_S = 1.0
RECENT = 20

_lock = threading.Lock()


@dataclass
class JobState:
    running: bool = False
    dry_run: bool = True
    extract: bool = False
    remove: bool = False
    scope: dict = field(default_factory=dict)
    total: int = 0
    done: int = 0
    #: Videos of the scope behind this run's last one: what a resume still has to do.
    remaining: int = 0
    #: Planned tracks by action, over the videos done so far (the dry run's result).
    planned: dict = field(default_factory=lambda: dict.fromkeys(sweep.ACTIONS, 0))
    extracted: int = 0
    removed: int = 0
    kept_unverified: int = 0
    skipped: int = 0
    failed: int = 0
    cancel_requested: bool = False
    cursor: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    last_file: str = ""
    error: str = ""
    recent: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


_state = JobState()


def get_state() -> dict:
    return _state.as_dict()


def is_running() -> bool:
    return _state.running


def cancel() -> bool:
    """Ask a running job to stop after the current video."""
    if not _state.running:
        return False
    _state.cancel_requested = True
    return True


def _saved_cursor(scope: dict, extract: bool, remove: bool) -> str:
    from db.repositories.config import ConfigRepository

    raw = ConfigRepository().get_config_entry(STATE_KEY)
    if not raw:
        return ""
    try:
        saved = json.loads(raw)
    except ValueError:
        return ""
    same = (
        saved.get("scope") == scope
        and saved.get("extract") == extract
        and saved.get("remove") == remove
    )
    return saved.get("cursor", "") if same and not saved.get("finished") else ""


def _save_cursor(*, finished: bool) -> None:
    from db.repositories.config import ConfigRepository

    payload = {
        "scope": _state.scope,
        "extract": _state.extract,
        "remove": _state.remove,
        "cursor": _state.cursor,
        "finished": finished,
    }
    ConfigRepository().save_config_entry(STATE_KEY, json.dumps(payload))


def start(
    app,
    items: list[dict],
    *,
    scope: dict,
    extract: bool,
    remove: bool,
    dry_run: bool = True,
    limit: int | None = None,
    resume: bool = False,
    throttle_s: float | None = None,
) -> bool:
    """Start a run over ``items`` (the videos of ``scope``). False when one is running.

    Raises ``SweepRefusedError`` when a real run asks for an action that is switched off.
    """
    global _state

    if not dry_run:
        sweep.check_allowed(extract=extract, remove=remove)
    if resume:
        cursor = _saved_cursor(scope, extract, remove)
        if cursor:
            behind = [i for i in items if i["file_path"] > cursor]
            # Nothing is left behind the cursor: that pass is finished, so start a new one.
            # Videos added before the cursor would otherwise never be swept again.
            items = behind or items
    in_scope = len(items)
    if limit:
        items = items[:limit]
    pause = THROTTLE_S if throttle_s is None else throttle_s

    with _lock:
        if _state.running:
            return False
        _state = JobState(
            running=True,
            dry_run=dry_run,
            extract=extract,
            remove=remove,
            scope=scope,
            total=len(items),
            remaining=in_scope - len(items),
            started_at=datetime.now(UTC).isoformat(),
        )

    def _run():
        with app.app_context():
            try:
                _execute(items, pause, in_scope)
            except Exception as exc:  # noqa: BLE001 — a crash must not leave it "running"
                logger.exception("stream sweep failed: %s", exc)
                _state.error = str(exc)[:200]
            finally:
                _state.running = False
                _state.finished_at = datetime.now(UTC).isoformat()

    from services.background_tasks import submit_background

    try:
        submit_background(_run)
    except Exception:
        _state.running = False
        raise
    return True


def _record(result: sweep.VideoResult) -> None:
    _state.done += 1
    _state.extracted += result.extracted
    _state.removed += result.removed
    _state.kept_unverified += result.kept_unverified
    if result.status == "skipped":
        _state.skipped += 1
    elif result.status == "failed":
        _state.failed += 1
    _state.last_file = result.video
    entry = {"file": result.video, "status": result.status, "detail": result.detail}
    if result.plan is not None:
        for track in result.plan.tracks:
            _state.planned[track.action] = _state.planned.get(track.action, 0) + 1
        if _state.dry_run:
            # The dry run's whole point: what would happen, per track.
            entry["tracks"] = [t.as_dict() for t in result.plan.tracks]
    _state.recent.insert(0, entry)
    del _state.recent[RECENT:]


def _execute(items: list[dict], pause: float, in_scope: int | None = None) -> None:
    """Work through ``items``; ``in_scope`` is how many videos lay behind the cursor."""
    in_scope = len(items) if in_scope is None else in_scope
    cancelled = False
    for start in range(0, len(items), BATCH_SIZE):
        for item in items[start : start + BATCH_SIZE]:
            if _state.cancel_requested:
                cancelled = True
                break
            result = sweep.apply_plan(
                item, extract=_state.extract, remove=_state.remove, dry_run=_state.dry_run
            )
            _record(result)
            _state.cursor = item["file_path"]
            if pause and not _state.dry_run:
                time.sleep(pause)
        if cancelled:
            _state.remaining = in_scope - _state.done
            break
        if not _state.dry_run:
            _save_cursor(finished=False)
    if not _state.dry_run and _state.cursor:
        # Finished only when the list is exhausted: a run cut short by its limit or by
        # the user leaves the cursor for the next resume.
        _save_cursor(finished=_state.remaining <= 0)
