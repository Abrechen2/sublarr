"""The library audits as background jobs: started, polled, cancelled, last result kept.

Real data 2026-12: the duplicate-dialogue audit needed about four minutes per 4 000
sidecars on a NAS, inside one GET. Clients timed out and it took four calls to finish.
An audit now runs in the background pool; the GET answers at once with the last
finished result and the progress of a running pass. The last result is written to a
file under the config directory, so it is still there after a restart.

One job per audit, one run at a time per job.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


@dataclass
class _Progress:
    running: bool = False
    params: dict = field(default_factory=dict)
    done: int = 0
    total: int = 0
    files_read: int = 0
    cancel_requested: bool = False
    started_at: str | None = None
    finished_at: str | None = None
    error: str = ""


# Bumped when the shape of a stored result changes: a result saved by an older build (an RC
# or beta of the same release) would crash the panels that read it, so it is dropped.
RESULT_SCHEMA = 2


class AuditJob:
    """One audit: ``run(params, progress, should_stop) -> dict`` in the background."""

    def __init__(self, name: str):
        self.name = name
        self._lock = threading.Lock()
        self._progress = _Progress()
        self._result: dict | None = None
        self._result_loaded = False

    # -- result persistence ------------------------------------------------------------

    def _result_path(self) -> str | None:
        try:
            from config import get_settings

            folder = getattr(get_settings(), "config_dir", None)
        except Exception as exc:  # noqa: BLE001 — no settings: the result stays in memory
            logger.debug("%s: no config dir: %s", self.name, exc)
            return None
        return os.path.join(folder, "cache", f"{self.name}_result.json") if folder else None

    def _load_result(self) -> None:
        if self._result_loaded:
            return
        self._result_loaded = True
        path = self._result_path()
        if not path or not os.path.isfile(path):
            return
        try:
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            if (
                isinstance(saved, dict)
                and saved.get("schema") == RESULT_SCHEMA
                and isinstance(saved.get("result"), dict)
            ):
                self._result = saved
        except (OSError, ValueError) as exc:
            logger.warning("%s: saved result unreadable: %s", self.name, exc)

    def _save_result(self) -> None:
        path = self._result_path()
        if not path or self._result is None:
            return
        try:
            from utils.atomic_write import atomic_write_bytes

            os.makedirs(os.path.dirname(path), exist_ok=True)
            atomic_write_bytes(path, json.dumps(self._result).encode("utf-8"))
        except OSError as exc:
            logger.warning("%s: cannot save the result: %s", self.name, exc)

    # -- state ---------------------------------------------------------------------------

    def reset(self) -> None:
        """Forget progress and result (tests)."""
        with self._lock:
            self._progress = _Progress()
            self._result = None
            self._result_loaded = True

    def is_running(self) -> bool:
        return self._progress.running

    def progress(self) -> dict:
        """The progress alone, without reading the stored result from disk."""
        return asdict(self._progress)

    def state(self) -> dict:
        """``{"job": progress, "last": {params, finished_at, result} | None}``."""
        self._load_result()
        return {"job": asdict(self._progress), "last": self._result}

    def cancel(self) -> bool:
        """Ask a running pass to stop after the file it is reading."""
        if not self._progress.running:
            return False
        self._progress.cancel_requested = True
        return True

    def _on_progress(self, done: int, total: int, files_read: int = 0) -> None:
        self._progress.done, self._progress.total = done, total
        self._progress.files_read = files_read

    def _should_stop(self) -> bool:
        return self._progress.cancel_requested

    # -- run -----------------------------------------------------------------------------

    def start(self, app, run, params: dict) -> bool:
        """Start ``run`` with ``params``. False when a pass is already running."""
        with self._lock:
            if self._progress.running:
                return False
            self._progress = _Progress(
                running=True, params=dict(params), started_at=datetime.now(UTC).isoformat()
            )
        progress = self._progress

        def _run():
            with app.app_context():
                try:
                    result = run(params, self._on_progress, self._should_stop)
                    self._result = {
                        "schema": RESULT_SCHEMA,
                        "params": dict(params),
                        "finished_at": datetime.now(UTC).isoformat(),
                        "result": result,
                    }
                    self._result_loaded = True
                    self._save_result()
                except Exception as exc:  # noqa: BLE001 — a crash must not leave it "running"
                    logger.exception("%s failed: %s", self.name, exc)
                    progress.error = str(exc)[:200]
                finally:
                    progress.running = False
                    progress.finished_at = datetime.now(UTC).isoformat()

        from services.background_tasks import submit_background

        try:
            submit_background(_run)
        except Exception:
            progress.running = False
            raise
        return True


def _run_duplicate_dialogue(params: dict, progress, should_stop) -> dict:
    from services.duplicate_dialogue_audit import _CACHE_LIMIT, scan_duplicate_dialogue

    scan = scan_duplicate_dialogue(
        language=params.get("language"),
        instance=params.get("instance"),
        max_files=_CACHE_LIMIT,  # the job reads the whole library; it can be cancelled
        rank_embedded=True,
        progress=progress,
        should_stop=should_stop,
    )
    return scan.as_dict()


def _run_language_agreement(params: dict, progress, should_stop) -> dict:
    from services.language_agreement_audit import JOB_EMBEDDED_EXTRACTS, audit_language_agreement

    max_extracts = params.get("max_extracts")
    scan = audit_language_agreement(
        language=params.get("language"),
        max_extracts=JOB_EMBEDDED_EXTRACTS if max_extracts is None else max_extracts,
        text_check=bool(params.get("text_check")),
        progress=progress,
        should_stop=should_stop,
    )
    return scan.as_dict()


def _run_sign_cues(params: dict, progress, should_stop) -> dict:
    from config import get_settings
    from services.srt_sign_audit import auto_clean, scan_sign_cues

    scan = scan_sign_cues(
        language=params.get("language"),
        path=params.get("path"),
        progress=progress,
        should_stop=should_stop,
    )
    auto = None
    if not scan.cancelled and getattr(get_settings(), "sign_cue_auto_clean", False):
        auto = auto_clean(scan)
    result = scan.as_dict()
    if auto is not None:
        result["auto_cleaned"] = auto
    return result


duplicate_dialogue = AuditJob("duplicate_dialogue")
language_agreement = AuditJob("language_agreement")
sign_cues = AuditJob("sign_cues")

RUNNERS = {
    duplicate_dialogue.name: _run_duplicate_dialogue,
    language_agreement.name: _run_language_agreement,
    sign_cues.name: _run_sign_cues,
}


def start(job: AuditJob, app, params: dict) -> bool:
    return job.start(app, RUNNERS[job.name], params)
