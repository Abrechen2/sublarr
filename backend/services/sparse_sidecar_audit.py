"""Find full-subtitle sidecars that hold almost no dialogue, or stop early.

Prod 2026-12-04: a read-only scan over the whole library found 436 sidecars with
1-3 events instead of hundreds, or ending before half of the video. The health
sweep paces itself over the library and requeues once per file version, so only
one of them had been flagged and the items sat in slow-mode backoff.

The audit looks at the sidecars of the (video, language) pairs Sublarr wants, so
a stray extra in a language nobody asked for is not its business. A finding is

* ``sparse``    — the dialogue count is too low for the video's length (the verdict
                  of ``subtitle_dialogue``, shared with the scanners and the search);
* ``truncated`` — the last dialogue line starts before half of the video;
* ``unclear``   — no dialogue lines are counted but the file has many events. A
                  karaoke-heavy fansub ASS looks like that, and so does a style the
                  classifier does not know; it is listed, never requeued.

Requeueing moves the sparse file to the restorable subtitle trash and searches the
language again.
"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass

logger = logging.getLogger(__name__)

_SIDECAR_FORMATS = ("ass", "srt", "ssa", "vtt")

#: A video shorter than this says nothing about a cut-off subtitle.
MIN_VIDEO_S = 900.0

#: A sidecar whose last dialogue line starts before this share of the video is cut off.
TRUNCATED_BEFORE = 0.5

#: Dialogue lines needed before the end time is trusted (a handful of lines is
#: "sparse", not "truncated").
_MIN_LINES_FOR_TRUNCATION = 10

REQUEUE_VERDICTS = frozenset({"sparse", "truncated"})


@dataclass(frozen=True)
class SparseSidecarFinding:
    video: str
    language: str
    sidecar: str
    verdict: str
    dialogue_lines: int
    total_events: int
    last_event_s: float | None
    duration_s: float
    reason: str

    def as_dict(self) -> dict:
        return asdict(self)


def _measure(path: str) -> tuple[int, int, float | None] | None:
    """(dialogue lines, visible events, start of the last dialogue line) or None."""
    import subtitle_dialogue as sd

    counts = sd._sidecar_counts(path)
    if counts is None:
        return None
    lines, visible = counts
    last = None
    if lines >= _MIN_LINES_FOR_TRUNCATION:
        with open(path, "rb") as fh:
            starts = sd.dialogue_starts(fh.read())
        last = starts[-1] if starts else None
    return lines, visible, last


def _judge(path: str, video: str, language: str, duration: float) -> SparseSidecarFinding | None:
    """The finding for one sidecar, or None when it looks complete."""
    import subtitle_dialogue as sd

    measured = _measure(path)
    if measured is None:
        return None
    lines, visible, last = measured
    reason = sd.judge(lines, visible, duration).sparse_reason
    verdict = None
    if reason:
        verdict = "unclear" if lines == 0 and visible >= sd.RATED_DIALOGUE_EVENTS else "sparse"
    elif last is not None and last < duration * TRUNCATED_BEFORE:
        verdict = "truncated"
        reason = f"last dialogue at {last / 60:.0f} of {duration / 60:.0f} min"
    if verdict is None:
        return None
    return SparseSidecarFinding(
        video=video,
        language=language,
        sidecar=path,
        verdict=verdict,
        dialogue_lines=lines,
        total_events=visible,
        last_event_s=last,
        duration_s=duration,
        reason=reason or "",
    )


def _finding_for(video: str, language: str) -> SparseSidecarFinding | None:
    import subtitle_plausibility
    from translator import find_existing_target_file

    if not video or not os.path.isfile(video):
        return None
    duration = subtitle_plausibility.video_duration_s(video)
    if not duration or duration < MIN_VIDEO_S:
        return None
    found = None
    for fmt in _SIDECAR_FORMATS:
        path = find_existing_target_file(video, language, fmt)
        if not path or not os.path.isfile(path):
            continue
        finding = _judge(path, video, language, duration)
        if finding is None:
            return None  # one complete sidecar of the language is enough
        found = found or finding
    return found


def scan_sparse_sidecars(language: str | None = None) -> list[SparseSidecarFinding]:
    """Findings for every wanted (video, language) whose full sidecars are cut short."""
    from db.models.core import WantedItem
    from extensions import db

    query = db.session.query(WantedItem.file_path, WantedItem.target_language).filter(
        WantedItem.target_language.isnot(None),
        WantedItem.target_language != "",
        (WantedItem.subtitle_type.is_(None)) | (WantedItem.subtitle_type == "full"),
    )
    if language:
        query = query.filter(WantedItem.target_language == language)
    findings = []
    for video, lang in sorted(set(query)):
        try:
            finding = _finding_for(video, lang)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the audit
            logger.warning("sparse-sidecar audit: skipped %s (%s): %s", video, lang, exc)
            continue
        if finding is not None:
            findings.append(finding)
    return findings


def requeue_findings(findings: list[SparseSidecarFinding]) -> int:
    """Put each sparse or truncated sidecar in the restorable trash and search again.

    Returns how many (video, language) pairs were requeued. ``unclear`` findings are
    left alone. A sparse file that stays on disk still counts as the language's
    subtitle for the scanner unless automatic repair is on, so the search would never
    be asked for a replacement; the trash is restorable.
    """
    from services.sidecar_trash import trash_batch
    from services.suspect_sidecars import requeue_videos

    chosen = [f for f in findings if f.verdict in REQUEUE_VERDICTS]
    moved = set(trash_batch([f.sidecar for f in chosen]))
    pairs = sorted({(f.video, f.language) for f in chosen if f.sidecar in moved})
    if pairs:
        requeue_videos(pairs)
    logger.info("sparse-sidecar audit: %d of %d findings requeued", len(pairs), len(findings))
    return len(pairs)
