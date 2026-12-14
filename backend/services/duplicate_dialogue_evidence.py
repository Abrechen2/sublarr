"""Extra witnesses for a group of episodes whose sidecars hold the very same dialogue.

The duplicate audit knows that one dialogue sits in several episodes, but not which
episode it belongs to. The winning release (``provenance``) and the video's embedded
track are its first witnesses; these are cheap further ones that read only files and
the cached stream probe, never the network:

* ``sibling``: the video's sidecar of another language. Two tracks of one episode
  speak at the same moments, so the member either lines up with it or does not.
* ``runtime``: dialogue that starts after the video has ended is not this video's.
* ``header``: ASS/SSA files often name the episode or release they were made for.

Every witness answers :data:`FITS` or :data:`FOREIGN`, or nothing when it cannot tell.
The score of a member is the sum, and only the audit's ranking acts on it; nothing here
moves or deletes a file.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

FITS = "fits"
FOREIGN = "foreign"

#: Dialogue starting later than the video's length plus this many seconds is not its own.
RUNTIME_SLACK_S = 30.0
#: Header bytes read for the names a file carries about its own episode.
HEADER_BYTES = 4096
_HEADER_LINE = re.compile(
    r"^(?:;|title:|original script:|original translator:|update details:|script updated by:)"
    r"\s*(.*)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Evidence:
    kind: str
    verdict: str
    detail: str = ""

    def as_dict(self) -> dict:
        return {"kind": self.kind, "verdict": self.verdict, "detail": self.detail}


def score(evidence: list[Evidence]) -> int:
    """+1 per witness that says the member fits its video, -1 per witness that says it does not."""
    return sum(1 if e.verdict == FITS else -1 for e in evidence)


def sibling_evidence(
    starts: list[float] | None, sibling_starts: list[list[float]]
) -> Evidence | None:
    """Does the member speak when the video's sidecars of other languages speak?"""
    from services.language_agreement_audit import MIN_LIFT, MIN_LINES, agreement

    if not starts or len(starts) < MIN_LINES:
        return None
    lifts = [agreement(starts, other) for other in sibling_starts if len(other) >= MIN_LINES]
    if not lifts:
        return None
    best = round(max(lifts), 3)
    return Evidence("sibling", FITS if best >= MIN_LIFT else FOREIGN, f"lift {best}")


def runtime_evidence(starts: list[float] | None, duration_s: float | None) -> Evidence | None:
    """A member whose dialogue runs past the end of its video is another episode's."""
    if not starts or not duration_s:
        return None
    last = max(starts)
    if last > duration_s + RUNTIME_SLACK_S:
        return Evidence(
            "runtime", FOREIGN, f"dialogue until {last:.0f} s, video {duration_s:.0f} s"
        )
    return None


def header_names(content: bytes) -> tuple[str, ...]:
    """The comment and title lines of a subtitle file's header."""
    lines = content[:HEADER_BYTES].decode("utf-8", errors="ignore").splitlines()
    names = []
    for line in lines:
        found = _HEADER_LINE.match(line.strip().lstrip("﻿"))
        if found and found.group(1).strip():
            names.append(found.group(1).strip())
    return tuple(names)


def header_evidence(path: str, provenance_of) -> Evidence | None:
    """``provenance_of(names)`` is "match", "mismatch" or "unknown" for the video's episode."""
    try:
        with open(path, "rb") as fh:
            names = header_names(fh.read(HEADER_BYTES))
    except OSError:
        return None
    verdict = provenance_of(names) if names else "unknown"
    if verdict == "match":
        return Evidence("header", FITS, names[0][:80])
    if verdict == "mismatch":
        return Evidence("header", FOREIGN, names[0][:80])
    return None
