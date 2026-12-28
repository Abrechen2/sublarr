"""Does a subtitle's timing fit the video it is for?

Prod 2026-11 (Mushoku Tensei S01): three English sidecars passed every check
and sat next to the video for months. One ran 6 s late; two matched no line
of the episode at all (another cut), one of them ending 81 s after the video.
Name, episode number, language, length and kind were all right — only the
timing was wrong, and nothing looked at it.

The check compares when lines start. Two subtitles of the same video start
their lines at the same moments whatever their language, because both follow
the speech: on the reference library 85-100 % of a German track's lines found
an English line within 0.3 s. A track for another cut or episode finds 3-28 %
at any offset. A delay is only actionable if a single offset fits throughout.
A change of clock or a jump between scenes needs a preview in Studio.

A reference is needed for that, and a reference can be wrong too. An embedded
text track is part of the release and trusted; a sidecar of another language
is used only when no embedded track exists, and its verdict alone never
rejects every candidate (see ``providers.download_manager``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from services.timing_diagnosis import MAX_OFFSET_S, MIN_CUES, REVIEW_OFFSET_S, Diagnosis, analyse

logger = logging.getLogger(__name__)

FIT = "fit"
SHIFT = "shift"
MISMATCH = "mismatch"
UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class Alignment:
    offset_s: float
    match: float
    verdict: str
    review_kind: str | None = None


def diagnose(reference: list[float], candidate: list[float], *, limit=MAX_OFFSET_S) -> Diagnosis:
    """Map candidate starts to a reference in seconds. No proposal if inconclusive."""
    return analyse(reference, candidate, limit) or Diagnosis(UNCERTAIN)


def align(reference: list[float], candidate: list[float]) -> Alignment | None:
    """Conservative verdict for automated repair, using the legacy delay sign."""
    result = analyse(reference, candidate, REVIEW_OFFSET_S)
    if result is None:
        return None
    if result.kind in ("aligned", "offset"):
        if abs(result.segments[0][2]) > MAX_OFFSET_S:
            return Alignment(0, result.match, UNCERTAIN, "offset")
        return Alignment(
            -result.segments[0][2], result.match, FIT if result.kind == "aligned" else SHIFT
        )
    if result.kind in ("drift", "cut"):
        return Alignment(0, result.match, UNCERTAIN, result.kind)
    return Alignment(0, result.match, result.kind)


def shift_content(content: bytes, offset_s: float) -> bytes | None:
    """Move only SRT/ASS timestamps. A clipped first line needs human review."""
    from services.reference_sync import ReviewRequiredError, retime

    fmt = "srt" if b"-->" in content and b"[Events]" not in content else "ass"
    try:
        # Keep the existing document byte-for-byte, including its encoding.
        return retime(content, fmt, -round(offset_s * 1000), 86399)
    except ReviewRequiredError:
        return None


@dataclass(frozen=True)
class Reference:
    starts: list[float]
    #: An embedded track is part of the release; a sidecar may itself be wrong.
    trusted: bool
    source: str


# Codecs ffmpeg can turn into SRT for a timing reference (mov_text included:
# MP4 releases carry their only text track that way).
_TEXT_CODECS = frozenset({"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"})
_SIDECAR_SKIP_MODIFIERS = frozenset({"forced", "signs"})


def _embedded_starts(video_path: str) -> tuple[list[float], str] | None:
    """Dialogue starts of the first full embedded text track, or None. Never raises."""
    import os
    import subprocess
    import tempfile

    try:
        from remux import _safe_arg_path
        from services.subtitle_health.raw_io import list_subtitle_streams
        from utils.io_timeout import compute_io_timeout

        streams = [s for s in list_subtitle_streams(video_path) if s["codec"] in _TEXT_CODECS]
        streams.sort(key=lambda s: s["forced"])  # full tracks first
        if not streams or streams[0]["forced"]:
            return None
        stream = streams[0]
        fd, tmp_path = tempfile.mkstemp(suffix=".srt")
        os.close(fd)
        try:
            cmd = [
                "ffmpeg", "-v", "error", "-y", "-i", _safe_arg_path(video_path),
                "-map", f"0:s:{stream['sub_index']}", "-c:s", "srt", _safe_arg_path(tmp_path),
            ]  # fmt: skip
            done = subprocess.run(
                cmd, capture_output=True, timeout=compute_io_timeout(video_path, floor=300)
            )
            if done.returncode != 0:
                return None
            with open(tmp_path, "rb") as fh:
                starts = _dialogue_starts(fh.read())
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        if starts is None:
            return None
        return starts, f"embedded track {stream['sub_index']} ({stream['lang']})"
    except Exception as exc:  # noqa: BLE001 — no reference rather than a failed download
        logger.debug("Embedded timing reference skipped for %s: %s", video_path, exc)
        return None


def _dialogue_starts(content: bytes) -> list[float] | None:
    from subtitle_dialogue import dialogue_starts

    return dialogue_starts(content)


def _sidecar_starts(video_path: str, exclude_language: str) -> tuple[list[float], str] | None:
    """Dialogue starts of the fullest sidecar in another language, or None. Never raises."""
    try:
        from config_language_data import normalize_language_code
        from services.sidecar_scan import scan_subtitle_sidecars

        exclude = normalize_language_code(exclude_language or "")
        best: tuple[list[float], str] | None = None
        for entry in scan_subtitle_sidecars(video_path):
            if entry.get("combined") or entry.get("modifier") in _SIDECAR_SKIP_MODIFIERS:
                continue
            if normalize_language_code(entry.get("language") or "") == exclude:
                continue
            with open(entry["path"], "rb") as fh:
                starts = _dialogue_starts(fh.read())
            if starts and (best is None or len(starts) > len(best[0])):
                best = (starts, f"sidecar {entry['path']}")
        return best
    except Exception as exc:  # noqa: BLE001 — no reference rather than a failed download
        logger.debug("Sidecar timing reference skipped for %s: %s", video_path, exc)
        return None


def find_reference(video_path: str, language: str) -> Reference | None:
    """A timing reference for a ``language`` subtitle of ``video_path``, or None.

    Never the same language: the file being replaced may be the wrong one.
    """
    if not video_path:
        return None
    embedded = _embedded_starts(video_path)
    if embedded and len(embedded[0]) >= MIN_CUES:
        return Reference(embedded[0], True, embedded[1])
    sidecar = _sidecar_starts(video_path, language)
    if sidecar and len(sidecar[0]) >= MIN_CUES:
        return Reference(sidecar[0], False, sidecar[1])
    return None
