"""Offline studio primitives. Callers must authorize media and resolve the audio track.

No HTTP handlers, automatic backend selection, library writes or job registration.
"""

import json
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from whisper.audio import extract_audio_window_to_wav, normalize_audio_language
from whisper.base import AlignmentOptions, TranscriptionResult, WhisperBackend


def transcribe_selection(
    video: Path,
    *,
    audio_index: int,
    language: str,
    start_ms: int,
    end_ms: int,
    backend: WhisperBackend,
    word_timestamps: bool = False,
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
            studio_video=True,
        )
        options: AlignmentOptions = {}
        if backend.supports_word_timestamps is True:
            if word_timestamps:
                # Single-cue replacement and sync compare speech, not display duration.
                options["word_timestamps"] = True
            elif backend.name == "faster_whisper":
                options["word_timestamps"] = True
                options["subtitle_draft"] = True
        return backend.transcribe(wav, language, task="transcribe", **options)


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


preview_slot = BoundedSemaphore(2)


def scene_clip(media: Path, start_ms: int, audio: int) -> bytes:
    """Decode only the requested window. The browser overlays the editable text."""
    with TemporaryDirectory(prefix="studio-scene-") as directory:
        output = Path(directory) / "scene.webm"
        run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi",
                "-ss",
                f"{start_ms / 1000:.3f}",
                "-threads",
                "2",
                "-i",
                str(media),
                "-t",
                "10",
                "-map",
                "0:V:0",
                "-map",
                f"0:a:{audio}?",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vf",
                "scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-fps_mode",
                "vfr",
                "-c:v",
                "libvpx",
                "-deadline",
                "realtime",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-b:v",
                "1100k",
                "-c:a",
                "libopus",
                "-ac",
                "2",
                "-fs",
                "8000000",
                str(output),
            ],
            check=True,
            timeout=45,
            capture_output=True,
        )
        if output.stat().st_size < 1024:
            raise RuntimeError("Empty scene")
        return output.read_bytes()


def media_duration_ms(media: Path) -> int | None:
    """Optional timeline metadata. A missing duration must not block scene editing."""
    return media_info(media, include_audio=False)[0]


def media_info(media: Path, *, include_audio: bool) -> tuple[int | None, list[str]]:
    """One bounded local probe, preserving audio stream order even for missing tags."""
    from subprocess import SubprocessError

    try:
        result = run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi",
                "-select_streams",
                "a",
                "-show_entries",
                "format=duration:stream_tags=language" if include_audio else "format=duration",
                "-of",
                "json",
                str(media),
            ],
            capture_output=True,
            check=True,
            timeout=8,
        )
        metadata = json.loads(result.stdout)
        languages = [
            normalize_audio_language(stream.get("tags", {}).get("language"))
            for stream in metadata.get("streams", [])[:256]
        ]
    except (OSError, SubprocessError, ValueError, TypeError, AttributeError):
        return None, []
    try:
        duration = round(float(metadata.get("format", {}).get("duration")) * 1000)
    except (TypeError, ValueError, OverflowError, AttributeError):
        return None, languages
    return (duration if 0 < duration <= 86_400_000 else None), languages
