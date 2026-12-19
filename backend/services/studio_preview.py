"""Offline studio primitives. Callers must authorize media and resolve the audio track.

No HTTP handlers, automatic backend selection, library writes or job registration.
"""

from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from whisper.audio import extract_audio_window_to_wav
from whisper.base import TranscriptionResult, WhisperBackend


def transcribe_selection(
    video: Path,
    *,
    audio_index: int,
    language: str,
    start_ms: int,
    end_ms: int,
    backend: WhisperBackend,
) -> TranscriptionResult:
    """Return a draft relative to the selected window; never overwrite a sidecar."""
    if audio_index < 0 or start_ms < 0 or end_ms - start_ms < 100:
        raise ValueError("Invalid track or audio window (minimum 100 ms)")
    if not language.strip():
        raise ValueError("Select a source language")
    with TemporaryDirectory(prefix="studio-audio-") as directory:
        wav = str(Path(directory) / "selection.wav")
        extract_audio_window_to_wav(
            str(video.resolve(strict=True)),
            audio_index,
            wav,
            start_ms / 1000,
            (end_ms - start_ms) / 1000,
        )
        return backend.transcribe(wav, language, task="transcribe")


def reference_clip(video: Path, *, audio_index: int, ass_index: int, duration_ms: int) -> bytes:
    """Short WebM preview for a trusted local MKV with embedded ASS and fonts.

    Use the source timestamps when rendering, even on variable frame rate input.
    Map exactly one audio stream so browser audio track APIs are unnecessary.
    """
    if min(audio_index, ass_index) < 0 or not 100 <= duration_ms <= 10000:
        raise ValueError("Invalid stream or preview duration")
    with TemporaryDirectory(prefix="studio-preview-") as directory:
        # Never interpolate a source path into the filter expression.
        (Path(directory) / "clip.mkv").symlink_to(video.resolve(strict=True))
        run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-i",
                "clip.mkv",
                "-map",
                "0:v:0",
                "-map",
                f"0:a:{int(audio_index)}",
                "-t",
                f"{duration_ms / 1000:.3f}",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vf",
                f"subtitles=clip.mkv:si={int(ass_index)},scale=640:360:force_original_aspect_ratio=decrease",
                "-fps_mode",
                "vfr",
                "-c:v",
                "libvpx",
                "-pix_fmt",
                "yuv420p",
                "-deadline",
                "realtime",
                "-threads",
                "2",
                "-b:v",
                "800k",
                "-c:a",
                "libopus",
                "-ac",
                "1",
                "-f",
                "webm",
                "preview.webm",
            ],
            cwd=directory,
            check=True,
            timeout=60,
            capture_output=True,
        )
        data = (Path(directory) / "preview.webm").read_bytes()
        if not data:
            raise RuntimeError("Empty preview")
        return data
