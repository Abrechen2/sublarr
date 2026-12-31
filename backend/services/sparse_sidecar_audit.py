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
language again. A language can have a sidecar in several formats; all of them go, or the
one left behind would still count as the language's subtitle.
"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass, replace

logger = logging.getLogger(__name__)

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
    #: The language's sidecars in other formats, all of them cut short as well.
    other_sidecars: tuple[str, ...] = ()
    #: Each sidecar's bytes at the time its dialogue was counted.
    digests: tuple[tuple[str, str], ...] = ()

    def as_dict(self) -> dict:
        return asdict(self)


def _measure(path: str) -> tuple[int, int, float | None, str] | None:
    """Dialogue lines, visible events, last dialogue start and file digest."""
    import subtitle_dialogue as sd

    counts = sd.sidecar_measurement(path)
    if counts is None:
        return None
    lines, visible, digest = counts
    last = None
    if lines >= _MIN_LINES_FOR_TRUNCATION:
        with open(path, "rb") as fh:
            starts = sd.dialogue_starts(fh.read())
        last = starts[-1] if starts else None
    return lines, visible, last, digest


def _judge(path: str, video: str, language: str, duration: float) -> SparseSidecarFinding | None:
    """The finding for one sidecar, or None when it looks complete."""
    import subtitle_dialogue as sd

    measured = _measure(path)
    if measured is None:
        return None
    lines, visible, last, digest = measured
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
        digests=((path, digest),),
    )


def _finding_for(video: str, language: str) -> SparseSidecarFinding | None:
    import subtitle_plausibility
    from services.sidecar_lookup import is_partial, matching_sidecars

    if not video or not os.path.isfile(video):
        return None
    duration = subtitle_plausibility.video_duration_s(video)
    if not duration or duration < MIN_VIDEO_S:
        return None
    found: list[SparseSidecarFinding] = []
    for path, parsed in matching_sidecars(video, language):
        if is_partial(parsed):
            continue
        if parsed.modifiers:
            return None  # An accessibility variant can serve the language. Leave it alone.
        finding = _judge(path, video, language, duration)
        if finding is None:
            return None  # one complete sidecar of the language is enough
        found.append(finding)
    if not found:
        return None
    # A format the counter cannot judge may be the full subtitle: then nothing is requeued.
    lead = next((f for f in found if f.verdict not in REQUEUE_VERDICTS), found[0])
    others = tuple(f.sidecar for f in found if f is not lead)
    return replace(lead, other_sidecars=others, digests=tuple(d for f in found for d in f.digests))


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
    from services.suspect_sidecars import _file_digest, requeue_videos

    chosen = [
        f
        for f in findings
        if f.verdict in REQUEUE_VERDICTS
        and f.digests
        and all(_file_digest(path) == digest for path, digest in f.digests)
    ]
    moved = set(
        trash_batch(
            [path for f in chosen for path in (f.sidecar, *f.other_sidecars)],
            log_action="requeued",
            summary_key="sparse_requeued",
            expected_sha256={path: digest for f in chosen for path, digest in f.digests},
        )
    )
    # Searched again only when every format is out of the way: one left on disk would
    # still count as the language's subtitle.
    pairs = sorted(
        {
            (f.video, f.language)
            for f in chosen
            if all(path in moved for path in (f.sidecar, *f.other_sidecars))
        }
    )
    if pairs:
        requeue_videos(pairs)
    logger.info("sparse-sidecar audit: %d of %d findings requeued", len(pairs), len(findings))
    return len(pairs)
