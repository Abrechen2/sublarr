"""Subgen backend -- external ASR API for speech-to-text.

Delegates transcription to an external Subgen instance running Whisper.
This is the simpler backend: just POST audio to /asr and get SRT back.
No local GPU/model management required.
"""

import logging
import os
import re
import time
import uuid
from collections.abc import Callable
from contextlib import closing

import requests

from security_utils import get_with_checked_redirects, validate_service_url
from whisper.base import TranscriptionResult, WhisperBackend

logger = logging.getLogger(__name__)


def _parse_srt_duration(srt_content: str) -> float:
    """Estimate duration from the last timestamp in SRT content.

    Args:
        srt_content: SRT-formatted string

    Returns:
        Estimated duration in seconds (from last end timestamp)
    """
    # Match SRT timestamps: HH:MM:SS,mmm
    timestamps = re.findall(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})", srt_content)
    if not timestamps:
        return 0.0

    # Use the last timestamp (end of last subtitle)
    last = timestamps[-1]
    hours, minutes, seconds, millis = int(last[0]), int(last[1]), int(last[2]), int(last[3])
    return hours * 3600 + minutes * 60 + seconds + millis / 1000


class _AudioUpload:
    """Single fixed multipart field with Content-Length and bounded reads.

    Requests' files= API builds a second full copy of the recording in RAM.
    """

    def __init__(self, path: str):
        self.path = path
        self.boundary = uuid.uuid4().hex
        self.header = (
            f"--{self.boundary}\r\n"
            'Content-Disposition: form-data; name="audio_file"; filename="audio.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode("ascii")
        self.tail = f"\r\n--{self.boundary}--\r\n".encode("ascii")
        self.size = os.path.getsize(path)

    def __len__(self):
        return len(self.header) + self.size + len(self.tail)

    def __iter__(self):
        yield self.header
        with open(self.path, "rb") as wav:
            while chunk := wav.read(64 * 1024):
                yield chunk
        yield self.tail


class SubgenBackend(WhisperBackend):
    """External Subgen API transcription backend.

    Sends audio to an external Subgen instance (Whisper ASR server)
    via HTTP POST. The Subgen instance handles model loading, GPU
    management, and transcription internally.
    """

    name = "subgen"
    display_name = "Subgen (External API)"
    supports_gpu = False  # Remote -- we don't know
    supports_language_detection = True
    config_fields = [
        {
            "key": "endpoint",
            "label": "Subgen URL",
            "type": "text",
            "required": True,
            "default": "http://subgen:9000",
            "help": "URL of Subgen instance",
        },
        {
            "key": "timeout",
            "label": "Timeout (seconds)",
            "type": "number",
            "required": False,
            "default": "600",
            "help": "Request timeout for transcription",
        },
    ]

    def __init__(self, **config):
        super().__init__(**config)
        endpoint = config.get("endpoint", "http://subgen:9000")
        self.endpoint = endpoint.rstrip("/") if endpoint else "http://subgen:9000"
        try:
            self.timeout = int(config.get("timeout", "600"))
        except (ValueError, TypeError):
            self.timeout = 600

    def transcribe(
        self,
        audio_path: str,
        language: str = "",
        task: str = "transcribe",
        progress_callback: Callable[[float], None] | None = None,
        *,
        word_timestamps: bool = False,
        subtitle_draft: bool = False,
        initial_prompt: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe audio by sending it to the Subgen /asr endpoint.

        Args:
            audio_path: Path to the audio file (WAV, 16kHz mono)
            language: ISO 639-1 language code
            task: "transcribe" or "translate"
            progress_callback: Optional callback (limited: 10% on start, 90% on response)

        Returns:
            TranscriptionResult with SRT content
        """
        if word_timestamps or initial_prompt or subtitle_draft:
            return TranscriptionResult(
                success=False,
                error="Local recognition options are unavailable on Subgen",
                backend_name=self.name,
            )
        start_time = time.time()

        try:
            allowed, _ = validate_service_url(self.endpoint, allow_loopback=True)
            if not allowed:
                return TranscriptionResult(
                    success=False, error="Invalid Subgen destination", backend_name=self.name
                )
            if progress_callback:
                progress_callback(0.1)

            upload = _AudioUpload(audio_path)
            response = requests.post(
                f"{self.endpoint}/asr",
                params={"task": task, "language": language, "output": "srt"},
                headers={"Content-Type": f"multipart/form-data; boundary={upload.boundary}"},
                data=upload,
                allow_redirects=False,
                stream=True,
                timeout=self.timeout,
            )
            with closing(response):
                if response.status_code != 200:
                    return TranscriptionResult(
                        success=False,
                        error=f"Subgen API returned HTTP {response.status_code}",
                        backend_name=self.name,
                    )
                content = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    if len(content) + len(chunk) > 8 * 1024**2:
                        return TranscriptionResult(
                            success=False,
                            error="Oversized Subgen transcript",
                            backend_name=self.name,
                        )
                    content.extend(chunk)
                srt_content = content.decode("utf-8-sig")
            if progress_callback:
                progress_callback(0.9)
            if not srt_content or not srt_content.strip():
                return TranscriptionResult(
                    success=False,
                    error="Subgen returned empty transcription",
                    backend_name=self.name,
                )

            # Parse segment count (double newline separates SRT blocks)
            segment_count = len(
                [b for b in srt_content.replace("\r\n", "\n").strip().split("\n\n") if b.strip()]
            )
            duration = _parse_srt_duration(srt_content)
            elapsed_ms = (time.time() - start_time) * 1000

            logger.info(
                "Subgen transcription complete: %d segments, ~%.1fs duration, %.0fms",
                segment_count,
                duration,
                elapsed_ms,
            )

            return TranscriptionResult(
                srt_content=srt_content,
                detected_language=language,  # Subgen doesn't return this separately
                language_probability=0.0,
                duration_seconds=duration,
                segment_count=segment_count,
                backend_name=self.name,
                processing_time_ms=elapsed_ms,
            )

        except requests.exceptions.Timeout:
            elapsed_ms = (time.time() - start_time) * 1000
            return TranscriptionResult(
                success=False,
                error=f"Subgen request timed out after {self.timeout}s",
                backend_name=self.name,
                processing_time_ms=elapsed_ms,
            )
        except Exception as e:
            elapsed_ms = (time.time() - start_time) * 1000
            logger.error("Subgen transcription failed: %s", type(e).__name__)
            return TranscriptionResult(
                success=False,
                error="Subgen transcription failed",
                backend_name=self.name,
                processing_time_ms=elapsed_ms,
            )

    def health_check(self) -> tuple[bool, str]:
        """Check if Subgen is reachable.

        Tries /health first, then falls back to root /.

        Returns:
            (is_healthy, message) tuple
        """
        for path in ["/health", "/"]:
            try:
                resp = get_with_checked_redirects(
                    f"{self.endpoint}{path}",
                    allow_loopback=True,
                    timeout=10,
                )
                if resp.status_code == 200:
                    return True, "OK"
            except Exception:
                continue

        return False, f"Subgen not reachable at {self.endpoint}"

    def get_available_models(self) -> list[dict]:
        """Return empty list (models configured on Subgen side).

        Returns:
            Empty list -- Subgen manages its own models
        """
        return []
