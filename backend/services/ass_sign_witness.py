"""The fansub's own ASS tells which cues of its SRT are signs (Leadale, 2026-12-06).

An SRT cannot prove that a cue is a sign, the ASS it came from can: a sign is typeset in a
sign style (``Sign*``, ``OP``, ``Song``), positioned with ``\\pos``/``\\move``, or drawn. The
witness reads the ASS sources of a video, a ``.ass`` sidecar or an embedded ASS track in any
language (a translation changes the words, not the times), and judges an SRT cue by timing:

* ``sign``: events of sign kind start and end where the cue does, no dialogue event does,
* ``dialogue``: the reverse, so the cue is speech that merely looks like a label,
* ``None``: no evidence, or the source does not fit the SRT.

A source is used only when it fits the SRT: most of the SRT's cues start where an event of
the source starts. Another release (other cuts, other timing) is no witness.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

#: How far a cue's start/end may be from an event's start/end to count as the same moment.
START_TOLERANCE_MS = 700
END_TOLERANCE_MS = 1500
#: Share of the SRT's cues that must find an event of the source at their start.
MIN_FIT = 0.5
#: An event in a style where at most this share of the events is positioned is an outlier.
RARE_POSITIONED = 0.2
#: Embedded ASS tracks one scan may extract.
EXTRACT_BUDGET = 3000

_ASS_CODECS = ("ass", "ssa")


@dataclass
class _Source:
    signs: list[tuple[int, int]] = field(default_factory=list)
    dialogue: list[tuple[int, int]] = field(default_factory=list)

    def starts(self) -> list[int]:
        return sorted(s for s, _e in (*self.signs, *self.dialogue))


def _classify(text: str, all_signs: bool = False) -> _Source:
    """Split the events of an ASS document into sign-like and dialogue ones."""
    import pysubs2

    from ass_utils import POS_MOVE_RE, SIGNS_PATTERNS, contains_drawing

    subs = pysubs2.SSAFile.from_string(text)
    events = [e for e in subs.events if not e.is_comment and e.end > e.start]
    per_style: dict[str, list[bool]] = {}
    for event in events:
        per_style.setdefault(event.style, []).append(bool(POS_MOVE_RE.search(event.text)))
    positioned = {s: sum(v) / len(v) for s, v in per_style.items()}
    source = _Source()
    for event in events:
        pos = bool(POS_MOVE_RE.search(event.text))
        sign = (
            all_signs
            or bool(SIGNS_PATTERNS.search(event.style))
            or positioned[event.style] > 0.8
            or contains_drawing(event.text)
            or (pos and positioned[event.style] <= RARE_POSITIONED)
        )
        (source.signs if sign else source.dialogue).append((event.start, event.end))
    return source


def _near(events: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(
        abs(s - start) <= START_TOLERANCE_MS and abs(e - end) <= END_TOLERANCE_MS for s, e in events
    )


class Witness:
    """The ASS sources of one video, matched against one SRT's cues."""

    def __init__(self, sources: list[_Source]) -> None:
        self._sources = sources
        self._fitting: list[_Source] = []

    def fit(self, cues) -> bool:
        """Keep only the sources that fit the SRT; True when one does."""
        import bisect

        self._fitting = []
        for source in self._sources:
            starts = source.starts()
            if not starts or not cues:
                continue
            hits = 0
            for cue in cues:
                i = bisect.bisect_left(starts, cue.start_ms - START_TOLERANCE_MS)
                if i < len(starts) and starts[i] <= cue.start_ms + START_TOLERANCE_MS:
                    hits += 1
            if source.dialogue and hits / len(cues) >= MIN_FIT:
                self._fitting.append(source)
        if self._fitting:
            # A track of signs only has too few events to fit on its own; it belongs to the
            # same video as the full track that fits.
            self._fitting += [s for s in self._sources if not s.dialogue]
        return bool(self._fitting)

    def verdict(self, cue) -> str | None:
        sign = dialogue = False
        for source in self._fitting:
            sign = sign or _near(source.signs, cue.start_ms, cue.end_ms)
            dialogue = dialogue or _near(source.dialogue, cue.start_ms, cue.end_ms)
        if sign and not dialogue:
            return "sign"
        if dialogue and not sign:
            return "dialogue"
        return None


def _sidecar_sources(video: str) -> list[_Source]:
    from services.sidecar_scan import scan_subtitle_sidecars

    out: list[_Source] = []
    for sidecar in scan_subtitle_sidecars(video):
        if str(sidecar.get("format") or "").lower() not in _ASS_CODECS or sidecar.get("combined"):
            continue
        try:
            with open(sidecar["path"], encoding="utf-8-sig", errors="replace") as fh:
                out.append(_classify(fh.read()))
        except Exception as exc:  # noqa: BLE001 — an unreadable source is no witness
            logger.debug("ass witness: %s: %s", sidecar.get("path"), exc)
    return out


_cache: dict[tuple, list[_Source]] = {}
_CACHE_LIMIT = 400


def _embedded_sources(video: str, budget: list[int]) -> list[_Source]:
    from services.agreement_tracks import video_stamp
    from services.subtitle_health.raw_io import extract_track_raw, list_subtitle_streams
    from services.subtitle_signs import classify_stream

    stamp = video_stamp(video)
    if stamp is None:
        return []
    if stamp in _cache:
        return _cache[stamp]
    out: list[_Source] = []
    try:
        streams = [s for s in list_subtitle_streams(video) if s["codec"] in _ASS_CODECS]
    except Exception as exc:  # noqa: BLE001 — no probe, no witness
        logger.debug("ass witness: no streams for %s: %s", video, exc)
        return []
    for stream in streams:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        info = {
            "tags": {"title": stream["title"]},
            "disposition": {"forced": 1 if stream["forced"] else 0},
        }
        # A track titled "Signs & Songs" holds signs only; a forced one is neither.
        kind = classify_stream(info)
        if kind == "forced":
            continue
        try:
            raw = extract_track_raw(video, stream["sub_index"], stream["codec"])
            out.append(_classify(raw.decode("utf-8", errors="replace"), all_signs=kind != "full"))
        except Exception as exc:  # noqa: BLE001
            logger.debug("ass witness: track %s of %s: %s", stream["sub_index"], video, exc)
    if len(_cache) >= _CACHE_LIMIT:
        _cache.clear()
    _cache[stamp] = out
    return out


def witness_for(video: str, budget: list[int] | None = None) -> Witness | None:
    """The witness of ``video`` (``.ass`` sidecars and embedded ASS tracks), or None."""
    if not video or not os.path.isfile(video):
        return None
    budget = budget if budget is not None else [EXTRACT_BUDGET]
    sources = _sidecar_sources(video) + _embedded_sources(video, budget)
    return Witness(sources) if sources else None


def clear_cache() -> None:
    _cache.clear()


__all__ = ["Witness", "witness_for", "clear_cache"]
