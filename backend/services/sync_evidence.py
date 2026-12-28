"""Reuse the actual ffsubsync reference for a second, time-local check.

The engine's overall score alone cannot tell whether one part of the episode
moved. Export its 100 Hz speech mask in the same pass, outside the library.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


def speech_starts(speech: np.ndarray) -> list[float]:
    if speech.ndim != 1 or not 1 <= speech.size <= 8640000:
        return []
    sounding = speech > 0.5
    starts = np.flatnonzero(sounding & ~np.r_[False, sounding[:-1]])
    if len(starts) > 6000:
        return []
    return (starts / 100).tolist()


def measure(cmd, run):
    """Run a supplied (locked and time-limited) command, retaining only speech starts."""
    i = cmd.index("ffsubsync") + 1
    video = Path(cmd[i])
    if video.suffix.lower() not in {".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v", ".ts"}:
        return run(cmd), []
    with TemporaryDirectory(prefix="sync-reference-") as work:
        ref = Path(work, "reference" + video.suffix)
        try:
            ref.symlink_to(video.absolute())
        except (OSError, NotImplementedError):
            # Some platforms prohibit file symlinks. Never serialize beside the video.
            return run(cmd), []
        result = run([*cmd[:i], os.fspath(ref), "--serialize-speech", *cmd[i + 1 :]])
        data = ref.with_suffix(".npz")
        if result.returncode or not data.is_file():
            return result, []
        with np.load(data, allow_pickle=False) as archive:
            return result, speech_starts(archive["speech"])


def check_shift(subtitle_path: str, starts: list[float], shift_ms: int) -> None:
    """A positive conflict vetoes a global shift. Never infer a wrong episode here."""
    from services.video_sync import SyncSanityThresholdError
    from subtitle_dialogue import dialogue_starts
    from subtitle_timing import MIN_CUES

    if len(starts) < MIN_CUES:
        return
    from subtitle_timing import diagnose

    times = dialogue_starts(Path(subtitle_path).read_bytes())
    if not times:
        return
    verdict = diagnose(starts, times)
    if verdict.kind in ("cut", "drift"):
        raise SyncSanityThresholdError(f"Timing review required: {verdict.kind}")
    if verdict.kind in ("offset", "aligned") and verdict.match >= 0.75:
        measured = verdict.segments[0][2]
        if abs(measured * 1000 - shift_ms) > 750:
            raise SyncSanityThresholdError("Timing review required: conflicting offsets")
