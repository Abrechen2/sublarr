"""Audio extraction utilities for Whisper speech-to-text.

Provides ffprobe-based audio stream selection and ffmpeg-based audio
extraction to 16kHz mono WAV (optimal for Whisper models).
"""

import json
import logging
import os
import re
import subprocess

from config_language_data import SUPPORTED_LANGUAGES, normalize_language_code

logger = logging.getLogger(__name__)

_AUDIO_CODES = {item["code"] for item in SUPPORTED_LANGUAGES} | {"haw", "yue"}


# Dispositions are the most reliable signal. Releases without them often use
# only the track label. An explicit track choice still bypasses this filter.
_AUXILIARY_FLAGS = ("comment", "visual_impaired", "descriptions", "clean_effects", "karaoke")
_AUXILIARY_TITLE = re.compile(
    r"\b(?:commentar(?:y|ies)|commentaires?|comentarios?|audio[- ]?deskription|"
    r"hörfilm(?:fassung)?|hörfassung|audio[- ]?description|descriptive audio|"
    r"described video|ad|комментарии)\b|kommentar(?:e)?\b|コメンタリー|音声解説|副音声",
    re.IGNORECASE,
)

# WAV has no presentation timestamps. Preserve leading delay and packet gaps
# as silence instead of moving every later Whisper timestamp forward.
_WAV_ARGS = (
    "-af",
    "aresample=16000:async=1:first_pts=0",
    "-acodec",
    "pcm_s16le",
    "-ar",
    "16000",
    "-ac",
    "1",
)


def normalize_audio_language(tag: str | None) -> str:
    """Map ISO and regional media tags to speech codes. Never infer a missing tag."""
    if not isinstance(tag, str):
        return ""
    base = tag.strip().replace("_", "-").split("-")[0]
    code = normalize_language_code(base).split("-")[0]
    return code if code in _AUDIO_CODES else ""


def get_audio_streams(file_path: str) -> list[dict]:
    """Get audio stream information from a media file using ffprobe.

    Args:
        file_path: Path to the media file

    Returns:
        List of audio stream dicts with index, language, codec, channels

    Raises:
        RuntimeError: If ffprobe fails or is not available
    """
    if not os.path.exists(file_path):
        raise RuntimeError(f"File not found: {file_path}")

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a",
        "-print_format",
        "json",
        "-show_streams",
        file_path,
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=30,
        )
    except FileNotFoundError:
        raise RuntimeError("ffprobe not found. Install ffmpeg to enable audio analysis.")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffprobe timed out analyzing: {file_path}")

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"ffprobe failed (code {proc.returncode}): {stderr}")

    try:
        data = json.loads(proc.stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as e:
        raise RuntimeError(f"ffprobe returned invalid JSON: {e}")

    streams = data.get("streams", [])
    result = []
    for idx, stream in enumerate(streams):
        tags = stream.get("tags") or {}
        language = tags.get("language") or tags.get("lang") or "und"
        result.append(
            {
                "stream_index": idx,
                "codec": stream.get("codec_name", "unknown"),
                "channels": stream.get("channels", 0),
                "language": language,
                "title": tags.get("title") or tags.get("handler_name") or "",
                "disposition": stream.get("disposition") or {},
            }
        )

    return result


def is_dialogue_track(track: dict, language: str) -> bool:
    """Require matching language metadata and exclude labelled auxiliary tracks."""
    preferred = normalize_audio_language(language)
    if not preferred or normalize_audio_language(track.get("language")) != preferred:
        return False
    return not _is_auxiliary(track)


def _is_auxiliary(track: dict) -> bool:
    flags = track.get("disposition") or {}
    if any(flags.get(name) for name in _AUXILIARY_FLAGS):
        return True
    title = (track.get("title") or "").replace("_", " ")
    return bool(_AUXILIARY_TITLE.search(title))


def spoken_language(file_path: str, preferred: str, target: str, index: int | None = None) -> str:
    """The language to listen for, which need not be the subtitle source language.

    A pinned track decides. Otherwise dialogue in the preferred language wins,
    then the default tagged dialogue track that is not already in the target
    language. ``preferred`` is returned when no tag says otherwise, so track
    selection reports the problem instead of guessing.
    """
    streams = get_audio_streams(file_path)
    if index is not None:
        pinned = streams[index] if 0 <= index < len(streams) else {}
        return normalize_audio_language(pinned.get("language")) or preferred
    if any(is_dialogue_track(track, preferred) for track in streams):
        return preferred
    others = [
        track
        for track in streams
        if normalize_audio_language(track.get("language")) not in ("", target)
        and not _is_auxiliary(track)
    ]
    if not others:
        return preferred
    best = max(others, key=lambda t: bool((t.get("disposition") or {}).get("default")))
    return normalize_audio_language(best.get("language"))


def select_audio_track(file_path: str, preferred_language: str = "ja") -> dict:
    """Choose matching dialogue, preferring the default. Never guess a missing language."""
    matches = [
        track
        for track in get_audio_streams(file_path)
        if is_dialogue_track(track, preferred_language)
    ]
    if not matches:
        raise RuntimeError(
            "No dialogue track matching the requested language. "
            "Choose a track and spoken language in Studio."
        )
    return max(matches, key=lambda track: bool((track.get("disposition") or {}).get("default")))


def get_audio_track_by_index(file_path: str, index: int) -> dict:
    """Return the audio stream dict for an explicit 0-based track index.

    Args:
        file_path: Path to the media file
        index: 0-based audio stream index

    Returns:
        Stream dict with stream_index, language, codec, channels, title

    Raises:
        ValueError: If index is out of range for the file's audio streams
        RuntimeError: If ffprobe fails (propagated from get_audio_streams)
    """
    streams = get_audio_streams(file_path)
    if not streams or index >= len(streams):
        raise ValueError(
            f"Audio track index {index} out of range: file has {len(streams)} audio track(s)"
        )
    track = streams[index]
    logger.info(
        "Using pinned audio track %d (%s, %s, %dch)",
        index,
        track["language"],
        track["codec"],
        track["channels"],
    )
    return track


def extract_audio_window_to_wav(
    file_path: str,
    stream_index: int,
    output_path: str,
    start_s: float,
    duration_s: float,
    *,
    studio_video: bool = False,
) -> str:
    """Extract a *time window* of an audio track to 16kHz mono WAV.

    Same output format as :func:`extract_audio_to_wav` but only the slice
    ``[start_s, start_s + duration_s)``. Used by multi-segment sampling
    (dubtitle Tier-2 scoring, and the planned A1 language-ID vote) so we
    transcribe a few short windows instead of a whole episode. ``-ss`` is
    placed before ``-i`` for a fast input seek.

    Raises:
        RuntimeError: If ffmpeg fails, is not installed, or produces no output.
    """
    cmd = [
        "ffmpeg",
        *(
            [
                "-nostdin",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi",
            ]
            if studio_video
            else []
        ),
        "-ss",
        f"{max(0.0, start_s):.3f}",
        "-i",
        file_path,
        "-map",
        f"0:a:{stream_index}",
        # Limit the output timeline. An input bound can discard the first packet
        # and leave no timestamp from which to reconstruct a silent opening.
        "-t",
        f"{max(0.1, duration_s):.3f}",
        *_WAV_ARGS,
        "-y",
        output_path,
    ]

    logger.info(
        "Sampling audio track %d window [%.1fs +%.1fs] from %s",
        stream_index,
        start_s,
        duration_s,
        os.path.basename(file_path),
    )

    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
    except FileNotFoundError:
        raise RuntimeError("ffmpeg not found. Install ffmpeg to enable audio sampling.")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffmpeg audio sampling timed out (120s): {file_path}")

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"ffmpeg failed (code {proc.returncode}): {stderr}")

    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError(f"ffmpeg produced no audio window: {output_path}")

    return output_path


def extract_audio_to_wav(
    file_path: str,
    stream_index: int,
    output_path: str,
) -> str:
    """Extract an audio track to 16kHz mono WAV (optimal for Whisper).

    Args:
        file_path: Path to the media file
        stream_index: Audio stream index to extract
        output_path: Path to write the WAV file

    Returns:
        The output_path on success

    Raises:
        RuntimeError: If ffmpeg fails or is not available
    """
    cmd = [
        "ffmpeg",
        "-i",
        file_path,
        "-map",
        f"0:a:{stream_index}",
        *_WAV_ARGS,
        "-y",  # Overwrite output
        output_path,
    ]

    logger.info(
        "Extracting audio track %d from %s to %s",
        stream_index,
        os.path.basename(file_path),
        os.path.basename(output_path),
    )

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=300,  # 5 minutes for long files
        )
    except FileNotFoundError:
        raise RuntimeError("ffmpeg not found. Install ffmpeg to enable audio extraction.")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffmpeg audio extraction timed out (300s): {file_path}")

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"ffmpeg failed (code {proc.returncode}): {stderr}")

    if not os.path.exists(output_path):
        raise RuntimeError(f"ffmpeg did not produce output file: {output_path}")

    file_size = os.path.getsize(output_path)
    logger.info(
        "Extracted audio: %s (%.1f MB)",
        os.path.basename(output_path),
        file_size / (1024 * 1024),
    )

    return output_path
