"""Reuse the actual ffsubsync reference for a second, time-local check.

The engine's overall score alone cannot tell whether one part of the episode
moved. Export its 100 Hz speech mask in the same pass, outside the library.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

_RATE = 100  # ffsubsync speech frames per second
_STEP = 5  # lag resolution in frames
_SPAN_S = 30.0  # offsets searched either side of the proposed shift
_PART = 0.15  # smallest share of the lines that may veto on its own
_SAME_S = 1.5  # a part this close to the proposed shift agrees with it
# Gain of a part elsewhere, in standard deviations of its own scores over all
# offsets. Measured on twelve episodes with audio-only speech detection:
# correct files up to 3.3, a 6 s cut through the middle 3.6 to 7 (one 2.8).
# A cut that moves only the last fifth is found about half of the time.
_VETO = 3.5
# A gain below this share of the lines' duration is rounding, not evidence.
_MIN_GAIN = 0.03
# Real episodes measured 21-70 % speech; a nearly silent mask decides nothing.
_MIN_SPEECH = 0.1


def speech_mask(speech: np.ndarray) -> np.ndarray | None:
    if speech.ndim != 1 or not 1 <= speech.size <= 8640000:
        return None
    return speech > 0.5


def speech_starts(speech: np.ndarray | None) -> list[float]:
    """Onsets in seconds, for Studio's alignment against cue starts."""
    if speech is None:
        return []
    starts = np.flatnonzero(speech & ~np.r_[False, speech[:-1]])
    return (starts / _RATE).tolist() if len(starts) <= 6000 else []


def measure(cmd, run):
    """Run a supplied (locked and time-limited) command, retaining only the speech mask."""
    i = cmd.index("ffsubsync") + 1
    video = Path(cmd[i])
    if video.suffix.lower() not in {".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v", ".ts"}:
        return run(cmd), None
    with TemporaryDirectory(prefix="sync-reference-") as work:
        ref = Path(work, "reference" + video.suffix)
        try:
            ref.symlink_to(video.absolute())
        except (OSError, NotImplementedError):
            # Some platforms prohibit file symlinks. Never serialize beside the video.
            return run(cmd), None
        result = run([*cmd[:i], os.fspath(ref), "--serialize-speech", *cmd[i + 1 :]])
        data = ref.with_suffix(".npz")
        if result.returncode or not data.is_file():
            return result, None
        with np.load(data, allow_pickle=False) as archive:
            return result, speech_mask(archive["speech"])


def stretch_conflict(speech: np.ndarray, lines: list[tuple[int, int]], shift_s: float) -> float:
    """How clearly a run of lines (start, end in ms) fits the speech elsewhere.

    One overall score cannot tell whether part of the episode moved, and speech
    onsets are too dense to compare with line starts. So each line is scored by
    the speech it covers at every offset, and every long run of lines is
    compared between the proposed shift and its own best offset. Voice
    detection is noisy, hence the gain is measured against the run's own noise.
    """
    total = np.zeros(speech.size + 1)
    np.cumsum(speech - speech.mean(), out=total[1:])
    start, end = (np.asarray(lines, dtype=np.int64).T * _RATE) // 1000
    centre = round(shift_s * _RATE / _STEP) * _STEP
    span = int(_SPAN_S * _RATE)
    # Around zero too: after a long jump the lines that were already right sit
    # further from the proposed shift than any search window.
    lags = np.union1d(
        np.arange(centre - span, centre + span + 1, _STEP), np.arange(-span, span + 1, _STEP)
    )
    here = int(np.searchsorted(lags, centre))
    sums = np.zeros((len(lines) + 1, lags.size))
    frames = np.concatenate(([0], np.cumsum(end - start)))
    for i, (first, last) in enumerate(zip(start, end)):
        covered = total[np.clip(last + lags, 0, speech.size)]
        covered = covered - total[np.clip(first + lags, 0, speech.size)]
        sums[i + 1] = sums[i] + covered
    shortest = max(40, int(len(lines) * _PART))
    edges = sorted({*range(0, len(lines), max(10, len(lines) // 20)), len(lines)})
    worst = 0.0
    for n, first in enumerate(edges):
        ends = [last for last in edges[n + 1 :] if last - first >= shortest]
        if not ends:
            continue
        scores = sums[ends] - sums[first]
        best = scores.argmax(axis=1)
        gain = scores[np.arange(len(ends)), best] - scores[:, here]
        noise = scores.std(axis=1)
        moved = np.abs(lags[best] - lags[here]) > _SAME_S * _RATE
        real = moved & (noise > 0) & (gain > _MIN_GAIN * (frames[ends] - frames[first]))
        worst = max(worst, float(np.where(real, gain / (noise + 1e-9), 0).max()))
    return worst


def _check_onsets(subtitle_path: str, speech: np.ndarray, shift_ms: int) -> None:
    """Line starts against speech onsets: exact when the reference is clean.

    ffsubsync takes an embedded subtitle track as reference when there is one.
    Then cuts, clock changes and wrong offsets show directly. Audio onsets are
    too dense for this comparison, which stays silent on them.
    """
    from services.timing_diagnosis import MIN_CUES
    from services.video_sync import SyncSanityThresholdError
    from subtitle_dialogue import dialogue_starts
    from subtitle_timing import diagnose

    starts = speech_starts(speech)
    times = dialogue_starts(Path(subtitle_path).read_bytes()) if len(starts) >= MIN_CUES else None
    if not times:
        return
    verdict = diagnose(starts, times)
    if verdict.kind in ("cut", "drift"):
        raise SyncSanityThresholdError(f"Timing review required: {verdict.kind}")
    if verdict.kind in ("offset", "aligned") and verdict.match >= 0.75:
        if abs(verdict.segments[0][2] * 1000 - shift_ms) > 750:
            raise SyncSanityThresholdError("Timing review required: conflicting offsets")


def check_shift(subtitle_path: str, speech: np.ndarray | None, shift_ms: int) -> None:
    """A positive conflict vetoes a global shift. Never infer a wrong episode here."""
    from services.timing_diagnosis import MAX_CUES, MIN_CUES
    from services.video_sync import SyncSanityThresholdError
    from subtitle_dialogue import dialogue_events

    if speech is None:
        return
    _check_onsets(subtitle_path, speech, shift_ms)
    if speech.mean() < _MIN_SPEECH:
        return
    events = dialogue_events(Path(subtitle_path).read_bytes())
    if not events or not MIN_CUES <= len(events) <= MAX_CUES:
        return
    lines = [(first, last) for first, last, _text in events]
    if stretch_conflict(speech, lines, shift_ms / 1000) > _VETO:
        raise SyncSanityThresholdError("Timing review required: cut")
