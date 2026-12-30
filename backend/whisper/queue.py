"""Whisper transcription queue with concurrency control.

Manages transcription jobs with a resizable concurrency limiter,
progress tracking via WebSocket, and persistent state in the whisper_jobs
DB table.
"""

import logging
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from db.whisper import create_whisper_job, update_whisper_job
from services.scheduler.cancellation import abort_requested
from translator.errors import TranslationAbortedError
from whisper.audio import (
    extract_audio_to_wav,
    get_audio_track_by_index,
    normalize_audio_language,
    select_audio_track,
)
from whisper.base import TranscriptionResult

if TYPE_CHECKING:
    from whisper import WhisperManager

logger = logging.getLogger(__name__)


@dataclass
class WhisperJob:
    """In-memory representation of a whisper transcription job."""

    job_id: str
    file_path: str
    language: str = ""
    audio_track_index: int | None = None  # Explicit track index; None = auto-select by language
    status: str = "queued"  # queued/extracting/transcribing/saving/completed/failed/cancelled
    progress: float = 0.0
    phase: str = ""
    result: TranscriptionResult | None = None
    error: str | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


def validate_transcript(
    result: TranscriptionResult, language: str, *, automatic: bool = False
) -> None:
    """Reject wrong-language, missing, truncated or malformed speech output."""
    import pysubs2

    from whisper.cues import cap_long_cues, reading_limits

    if result.detected_language and normalize_audio_language(result.detected_language) != language:
        raise ValueError("Transcript language does not match the selected audio")
    text = result.srt_content
    if not text or len(text) > 8 * 1024**2:
        raise ValueError("Empty or oversized transcript")
    cues = pysubs2.SSAFile.from_string(text, format_="srt")
    if (
        not cues
        or len(cues) != text.count("-->")
        or (result.segment_count and result.segment_count != len(cues))
        or any(c.start < 0 or c.end <= c.start or not c.plaintext.strip() for c in cues)
        or any(b.start < a.start for a, b in zip(cues, cues[1:]))
    ):
        raise ValueError("Incomplete transcript or invalid timestamps")
    if automatic and (
        any(b.start < a.end for a, b in zip(cues, cues[1:]))
        or (result.duration_seconds and cues[-1].end > round(result.duration_seconds * 1000))
    ):
        raise ValueError("Unreliable speech timing. Review the transcript in Studio.")
    if automatic:
        # A decoder stuck on a phrase can emit valid, non-overlapping timestamps.
        # Allow short chants and repeated dialogue. Never drop any text to repair a loop.
        previous, run_length = "", 0
        for cue in cues:
            phrase = "".join(c for c in cue.plaintext.casefold() if c.isalnum())
            run_length = run_length + 1 if phrase == previous else 1
            if len(phrase) >= 8 and run_length >= 12:
                raise ValueError("Speech recognition repeated the same phrase. Review in Studio.")
            previous = phrase
        # Last, so that shortening cannot hide an overlap or a cue past the end.
        if cap_long_cues(cues.events):
            result.srt_content = cues.to_string("srt")
    if automatic and not result.reading_limits:
        result.reading_limits = reading_limits(cues.events, round(result.duration_seconds * 1000))


class JobStorageError(RuntimeError):
    """The queue cannot track the job or deliver its result."""


class WhisperQueue:
    """Queue for managing Whisper transcription jobs with concurrency control.

    Uses a shared condition to limit concurrent transcriptions (typically 1
    for GPU workloads). Jobs are tracked in-memory and persisted to the DB.
    """

    def __init__(self, max_concurrent: int = 1):
        self._slots = threading.Condition()
        self._running = 0
        self._jobs: dict[str, WhisperJob] = {}
        self._lock = threading.Lock()
        self._max_concurrent = max_concurrent

    def set_limit(self, value: int):
        """Keep running work and queued jobs when the owner changes the limit."""
        with self._slots:
            self._max_concurrent = max(1, min(16, value))
            self._slots.notify_all()

    @contextmanager
    def inference_slot(self, *, blocking=True):
        """Share capacity with interactive Studio requests without blocking HTTP."""
        with self._slots:
            while blocking and self._running >= self._max_concurrent:
                if abort_requested():
                    raise TranslationAbortedError()
                self._slots.wait(timeout=0.5)
            acquired = self._running < self._max_concurrent
            if acquired:
                self._running += 1
        if not acquired:
            yield False
            return
        try:
            yield True
        finally:
            with self._slots:
                self._running -= 1
                self._slots.notify()

    def submit(
        self,
        job_id: str,
        file_path: str,
        language: str,
        source_language: str,
        whisper_manager: "WhisperManager",
        socketio=None,
        audio_track_index: int | None = None,
        *,
        automatic: bool = False,
        glossary: str = "",
        confirm_language: bool = False,
        expected_name: str | None = None,
    ) -> str:
        """Submit a new transcription job.

        Automatic translation already runs on a worker. It needs the actual
        transcript, so run inline under the same concurrency limit as manual jobs.

        Args:
            job_id: Unique job identifier
            file_path: Path to the media file
            language: Target language for transcription
            source_language: Source audio language for track selection
            whisper_manager: WhisperManager instance for transcription
            socketio: Optional Socket.IO instance for progress events
            audio_track_index: Explicit 0-based audio track index; None = auto-select by language

        Returns:
            The job_id
        """
        now = datetime.now(UTC)
        job = WhisperJob(
            job_id=job_id,
            file_path=file_path,
            language=language,
            audio_track_index=audio_track_index,
            status="queued",
            created_at=now,
        )

        with self._lock:
            # Completed manual transcripts remain retrievable from the database.
            finished = [
                key
                for key, entry in self._jobs.items()
                if entry.status in ("completed", "cancelled", "failed")
            ]
            for key in finished[:-32]:
                del self._jobs[key]
            self._jobs[job_id] = job

        # Persist to DB
        try:
            create_whisper_job(job_id, file_path, language, audio_track_index)
        except Exception as exc:
            with self._lock:
                self._jobs.pop(job_id, None)
            logger.error("Unable to create Whisper job %s (%s)", job_id, type(exc).__name__)
            raise JobStorageError("Unable to store the Whisper job") from exc

        from flask import current_app, has_app_context
        from werkzeug.local import LocalProxy

        # Do not let a queued recording follow a configuration change to a
        # different endpoint. Capture the selected instance, never its credentials.
        backend = whisper_manager.get_active_backend()
        if expected_name and backend and backend.name != expected_name:
            backend = None
        # Flask types current_app as the wrapped app. A worker needs the
        # concrete object behind its request-local proxy.
        app = cast(LocalProxy, current_app)._get_current_object() if has_app_context() else None

        def run():
            from contextlib import nullcontext

            with app.app_context() if app and not automatic else nullcontext():
                self._run_job(
                    job_id,
                    file_path,
                    language,
                    source_language,
                    audio_track_index,
                    whisper_manager,
                    socketio,
                    backend=backend,
                    automatic=automatic,
                    glossary=glossary,
                    confirm_language=confirm_language,
                )

        if automatic:
            run()
        else:
            threading.Thread(target=run, daemon=True, name=f"whisper-job-{job_id}").start()

        logger.info("Submitted whisper job %s for %s (language: %s)", job_id, file_path, language)
        return job_id

    def take_finished(self, job_id: str) -> WhisperJob | None:
        """Release the in-memory automatic job once its owner consumes the SRT."""
        with self._lock:
            return self._jobs.pop(job_id, None)

    def get_job(self, job_id: str) -> WhisperJob | None:
        """Get a job by ID."""
        with self._lock:
            return self._jobs.get(job_id)

    def get_all_jobs(self) -> list[WhisperJob]:
        """Get all jobs."""
        with self._lock:
            return list(self._jobs.values())

    def cancel_job(self, job_id: str) -> bool:
        """Cancel a job (best-effort, cannot interrupt active transcription).

        Args:
            job_id: Job to cancel

        Returns:
            True if the job was found and marked as cancelled
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            if job.status in ("completed", "failed", "cancelled"):
                return False
            job.status = "cancelled"

        # Update DB
        try:
            update_whisper_job(job_id, status="cancelled")
        except Exception as e:
            logger.error("Failed to update cancelled job %s in DB: %s", job_id, e)

        logger.info("Cancelled whisper job %s", job_id)
        return True

    def _run_job(
        self,
        job_id: str,
        file_path: str,
        language: str,
        source_language: str,
        audio_track_index: int | None,
        whisper_manager: "WhisperManager",
        socketio,
        *,
        backend=None,
        automatic=False,
        glossary="",
        confirm_language=False,
    ):
        """Execute a transcription job within the configured limit.

        Phases:
        1. extracting (0-10%): Select audio track + extract to temp WAV
        2. transcribing (10-95%): Run Whisper transcription
        3. saving (95-100%): Store result
        4. completed (100%): Done
        """
        temp_audio_path = None

        try:
            with self.inference_slot():
                if automatic and abort_requested():
                    raise TranslationAbortedError()
                # Check if cancelled while waiting
                with self._lock:
                    job = self._jobs.get(job_id)
                    if not job or job.status == "cancelled":
                        return

                now = datetime.now(UTC)
                self._update_job(
                    job_id, status="extracting", progress=0.0, phase="extracting", started_at=now
                )
                self._emit_progress(socketio, job_id, "extracting", 0.0, "Selecting audio track...")

                # Phase 1: Audio extraction (0-10%)
                if audio_track_index is not None:
                    track = get_audio_track_by_index(file_path, audio_track_index)
                else:
                    track = select_audio_track(
                        file_path, preferred_language=source_language or language or "ja"
                    )
                spoken = normalize_audio_language(track.get("language"))
                language = normalize_audio_language(language)
                if (
                    not spoken
                    and not automatic
                    and confirm_language
                    and audio_track_index is not None
                ):
                    spoken = language
                if not spoken:
                    raise ValueError(
                        "Audio language is unknown. Choose the spoken language in Studio."
                    )
                if automatic:
                    from whisper.audio import is_dialogue_track

                    if not is_dialogue_track(track, language):
                        raise ValueError("Selected track is not matching dialogue")
                if spoken != language:
                    raise ValueError(
                        "Audio language does not match the requested language. "
                        "Choose a matching track in Studio."
                    )
                from translator._helpers import _automatic_whisper_enabled, _is_whisper_enabled

                def authorised():
                    if automatic and abort_requested():
                        raise TranslationAbortedError()
                    if (
                        not backend
                        or not _is_whisper_enabled()
                        or (automatic and not _automatic_whisper_enabled())
                    ):
                        raise RuntimeError("Whisper unavailable or disabled")
                    if whisper_manager.get_active_backend() is not backend:
                        raise RuntimeError("Whisper destination changed. Start a new job.")
                    return job is not None and job.status != "cancelled"

                if not authorised():
                    return
                self._update_job(job_id, progress=0.05)
                self._emit_progress(
                    socketio,
                    job_id,
                    "extracting",
                    0.05,
                    f"Extracting audio track {track['stream_index']}...",
                )

                # Create temp file for extracted audio
                temp_fd, temp_audio_path = tempfile.mkstemp(suffix=".wav", prefix="whisper_")
                os.close(temp_fd)

                extract_audio_to_wav(file_path, track["stream_index"], temp_audio_path)
                if not authorised():
                    return
                self._update_job(job_id, progress=0.10)
                self._emit_progress(socketio, job_id, "extracting", 0.10, "Audio extracted")

                # Phase 2: Transcription (10-95%)
                self._update_job(job_id, status="transcribing", phase="transcribing")
                self._emit_progress(
                    socketio, job_id, "transcribing", 0.10, "Starting transcription..."
                )

                def progress_callback(ratio: float):
                    """Map Whisper progress (0-1) to our 10-95% range."""
                    mapped = 0.10 + (ratio * 0.85)
                    self._update_job(job_id, progress=mapped)
                    self._emit_progress(socketio, job_id, "transcribing", mapped, "Transcribing...")

                start_time = time.time()
                result = whisper_manager.transcribe(
                    temp_audio_path,
                    language,
                    progress_callback,
                    expected_backend=backend,
                    glossary=glossary,
                    precise=True,
                )
                if not authorised():
                    return
                elapsed_ms = (time.time() - start_time) * 1000

                if not result.success:
                    raise RuntimeError(result.error or "Transcription failed")

                if automatic and result.backend_name == "subgen":
                    # The remote "duration" is just the final timestamp. Bound
                    # the result by the actual PCM we sent to the server.
                    import wave

                    with wave.open(temp_audio_path, "rb") as wav:
                        result.duration_seconds = wav.getnframes() / wav.getframerate()
                validate_transcript(result, language, automatic=automatic)

                # The transcript is enough once word timings have been applied.
                result.words = ()
                # Phase 3: Saving (95-100%)
                self._update_job(job_id, status="saving", progress=0.95, phase="saving")
                self._emit_progress(socketio, job_id, "saving", 0.95, "Saving result...")

                # Store result
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job:
                        job.result = result

                # Persist to DB
                try:
                    update_whisper_job(
                        job_id,
                        status="completed",
                        progress=1.0,
                        phase="completed",
                        backend_name=result.backend_name,
                        detected_language=result.detected_language,
                        language_probability=result.language_probability,
                        srt_content=result.srt_content,
                        segment_count=result.segment_count,
                        duration_seconds=result.duration_seconds,
                        processing_time_ms=elapsed_ms,
                        completed_at=datetime.now(UTC),
                    )
                except Exception as exc:
                    # Manual results are only available via the job API. A failed
                    # write must not leave the UI polling a "saving" row forever.
                    # The automatic owner can still consume its in-memory result.
                    if not automatic:
                        raise JobStorageError("Unable to save the transcript") from exc
                    logger.warning("Unable to persist automatic transcript %s", job_id)

                # The SRT above is an intermediate transcript. Only the translation
                # pipeline can record a download after publishing an actual sidecar.

                # Phase 4: Complete
                self._update_job(
                    job_id,
                    status="completed",
                    progress=1.0,
                    phase="completed",
                    completed_at=datetime.now(UTC),
                )
                self._emit_progress(socketio, job_id, "completed", 1.0, "Transcription complete")

                try:
                    from events import emit_event

                    emit_event(
                        "whisper_complete",
                        {
                            "job_id": job_id,
                            "segment_count": result.segment_count,
                            "detected_language": result.detected_language,
                            "duration_seconds": result.duration_seconds,
                            "processing_time_ms": elapsed_ms,
                        },
                    )
                except Exception:
                    logger.debug("Could not emit the whisper completion event", exc_info=True)

                logger.info(
                    "Whisper job %s completed: %d segments, %.1fs duration, %.0fms processing",
                    job_id,
                    result.segment_count,
                    result.duration_seconds,
                    elapsed_ms,
                )

        except TranslationAbortedError:
            self.cancel_job(job_id)
            self.take_finished(job_id)
            raise
        except Exception as e:
            if (job := self.get_job(job_id)) and job.status == "cancelled":
                return
            error_msg = str(e)
            logger.error("Whisper job %s failed: %s", job_id, error_msg)

            self._update_job(
                job_id,
                status="failed",
                error=error_msg,
                completed_at=datetime.now(UTC),
            )

            # Persist failure to DB
            try:
                update_whisper_job(
                    job_id,
                    status="failed",
                    error=error_msg[:500],
                    completed_at=datetime.now(UTC),
                )
            except Exception as db_err:
                logger.error("Failed to persist failed job %s: %s", job_id, db_err)

            try:
                from events import emit_event

                emit_event(
                    "whisper_failed",
                    {
                        "job_id": job_id,
                        "error": error_msg[:500],
                    },
                )
            except Exception:
                logger.debug("Could not emit the whisper failure event", exc_info=True)

        finally:
            # Clean up temp audio file
            if temp_audio_path and os.path.exists(temp_audio_path):
                try:
                    os.remove(temp_audio_path)
                    logger.debug("Cleaned up temp audio: %s", temp_audio_path)
                except OSError as e:
                    logger.warning("Failed to clean up temp audio %s: %s", temp_audio_path, e)

    def _update_job(self, job_id: str, **kwargs):
        """Publish phase changes and coarse progress for non-WebSocket clients."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status == "cancelled":
                return
            previous = job.progress
            for key, value in kwargs.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            persist = job.status in ("extracting", "transcribing", "saving") and (
                "phase" in kwargs or int(previous * 20) != int(job.progress * 20)
            )
        if persist:
            try:
                update_whisper_job(job_id, **kwargs)
            except Exception:
                logger.debug("Could not persist Whisper progress", exc_info=True)

    def _emit_progress(self, socketio, job_id: str, phase: str, progress: float, message: str):
        """Emit WebSocket progress event if socketio is available."""
        if socketio is None:
            return
        try:
            socketio.emit(
                "whisper_progress",
                {
                    "job_id": job_id,
                    "phase": phase,
                    "progress": round(progress, 3),
                    "message": message,
                },
            )
        except Exception:
            pass  # Non-critical -- don't let WebSocket errors break the job


_queue: WhisperQueue | None = None
_queue_lock = threading.Lock()


def shared_queue() -> WhisperQueue:
    """One capacity limit for scheduled, library, Studio and dubtitle work."""
    global _queue
    with _queue_lock:
        if _queue is None:
            from db.config import get_config_entry

            try:
                limit = int(get_config_entry("max_concurrent_whisper") or 1)
            except Exception:
                limit = 1
            _queue = WhisperQueue(max_concurrent=min(16, max(1, limit)))
        return _queue
