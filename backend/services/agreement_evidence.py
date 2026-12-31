"""Which subtitle of a video is the wrong one? The evidence rules of the agreement audit.

Real data 2026-12 (19 008 videos): "two sidecars do not time-match" raised 782 findings
and 1 of 40 sampled was a fault of the flagged file. Releases of one episode differ by a
second, split their lines differently or carry typesetting, and when two files really
disagree their timing cannot say which one is wrong. So a verdict needs a witness that
belongs to the video:

* an **embedded text track** — a sidecar that matches no embedded track at any offset
  is not this video's dialogue; one that matches at a constant shift is misaligned;
* the **video's length** — of two sidecars that disagree, the one whose lines start
  after the video has ended (or that stops halfway) is the one that does not fit;
* the **same dialogue next to another episode** — of two sidecars that disagree, the
  one that also lies next to another episode is the copy.

Without a witness the pair is counted as ``unclear`` and nothing is reported. Pure
functions over line start times: no file, no probe, no database.
"""

from __future__ import annotations

import bisect
import statistics
from collections import Counter
from dataclasses import dataclass
from itertools import combinations

#: Two lines within this many seconds are the same moment of the episode.
TOLERANCE_S = 0.6
#: Shifts (seconds) around the best offset that stand for "no relation": the match
#: left there is what chance gives for this density of lines.
_BASELINE_SHIFTS = (-30.0, -21.0, -13.0, -8.0, 8.0, 13.0, 21.0, 30.0)
#: The best offset is searched within this many seconds, in steps of ``_STEP_S``.
MAX_OFFSET_S = 90.0
_STEP_S = 0.25
#: Match above chance from which two tracks are the same dialogue ...
AGREE_LIFT = 0.25
#: ... and below which they have nothing in common. In between says nothing.
UNRELATED_LIFT = 0.12
#: Another cut of the same episode matches in stretches, each at its own offset: the
#: track is split into ``_STRETCHES`` and at least ``_MIN_STRETCHES`` must beat chance
#: by ``STRETCH_LIFT`` (a stretch of another episode reaches about 0.3 by chance).
_STRETCHES = 4
_MIN_STRETCHES = 2
STRETCH_LIFT = 0.4
#: A constant offset up to this is the difference between two releases (0 of 8 sampled
#: pairs 1 to 1.5 s apart were a problem); from ``MISALIGNED_OFFSET_S`` on it is a shift.
HARMLESS_OFFSET_S = 2.5
MISALIGNED_OFFSET_S = 3.0
#: Offsets of one sidecar against several tracks must agree within this to be one shift.
_SAME_SHIFT_S = 1.0
#: A line starting this long after the video's end cannot be shown.
PAST_END_TOLERANCE_S = 2.0
#: Lines past the end an unrelated file needs (one may be a translator credit).
MIN_CUES_PAST_END = 2
#: A file whose spoken lines are under this share of its events is typesetting (or
#: layered repeats); its line times say little about the dialogue.
MIN_SPOKEN_SHARE = 0.6
#: A file with at most this share of the other language's lines, and fewer than
#: ``SPARSE_PER_MINUTE`` lines per minute, holds signs and songs, not the dialogue.
FAR_FEWER_RATIO = 0.25
SPARSE_PER_MINUTE = 4.0
#: A file whose last line lies before this share of the video while the other
#: language reaches ``_FULL_UNTIL`` stops early.
ENDS_EARLY_BEFORE = 0.5
_FULL_UNTIL = 0.8

AGREE = "agree"
OFFSET = "offset"
UNRELATED = "unrelated"
WEAK = "weak"

KIND_CONTENT = "wrong_episode_or_content"
KIND_MISALIGNED = "misaligned"

EVIDENCE_EMBEDDED = "embedded_disagrees"
EVIDENCE_EMBEDDED_OWN = "embedded_own_language_disagrees"
EVIDENCE_EMBEDDED_OFFSET = "embedded_offset"
EVIDENCE_SIDECARS = "sidecars_disagree"
EVIDENCE_SIDECAR_OFFSET = "sidecar_offset"
EVIDENCE_PAST_END = "cues_past_video_end"
EVIDENCE_ENDS_EARLY = "ends_early"
EVIDENCE_FAR_FEWER = "far_fewer_lines"
EVIDENCE_TWIN = "same_dialogue_as_other_episode"
EVIDENCE_SYNOPSIS = "synopsis_names_other_episode"


@dataclass(frozen=True)
class Track:
    """The spoken lines of one sidecar (``path``) or embedded track (``stream``)."""

    language: str
    #: Sorted start times (seconds) of the spoken lines.
    starts: tuple[float, ...]
    #: Every event a viewer sees, typesetting included.
    visible: int = 0
    path: str = ""
    stream: int | None = None
    is_ass: bool = False
    #: Another episode's video that holds the very same dialogue in this language.
    twin_of: str = ""
    #: Fingerprint of the spoken lines (sidecars), to find that other episode.
    digest: str = ""
    #: Exact sidecar bytes read for the verdict, including non-dialogue changes.
    sha256: str = ""

    @property
    def lines(self) -> int:
        return len(self.starts)

    @property
    def typeset_heavy(self) -> bool:
        return self.lines < self.visible * MIN_SPOKEN_SHARE


@dataclass(frozen=True)
class Alignment:
    #: Seconds to add to the first track to meet the second, at the best match.
    offset_s: float
    share: float
    baseline: float
    lift: float
    #: Stretches of the track match at offsets of their own: another cut, not other content.
    piecewise: bool = False


@dataclass(frozen=True)
class Verdict:
    culprit: Track
    reference: Track
    kind: str
    evidence: tuple[str, ...]
    alignment: Alignment
    #: How late the culprit is against the reference (misaligned only).
    offset_s: float | None = None
    #: Evidence that carries numbers of its own (the synopsis witness: episode and scores).
    detail: dict | None = None


def _one_way(a, b, shift: float) -> float:
    hits = 0
    for t in a:
        t += shift
        i = bisect.bisect_left(b, t)
        if (i < len(b) and b[i] - t <= TOLERANCE_S) or (i and t - b[i - 1] <= TOLERANCE_S):
            hits += 1
    return hits / len(a) if a else 0.0


def _share(a, b, shift: float) -> float:
    """The smaller of both directions: a sparse track cannot match a dense one by chance."""
    return min(_one_way(a, b, shift), _one_way(b, a, -shift))


def _best_offset(a, b) -> float | None:
    """The shift of ``a`` at which most of its lines meet a line of ``b``."""
    votes: Counter[int] = Counter()
    for t in a:
        lo = bisect.bisect_left(b, t - MAX_OFFSET_S)
        hi = bisect.bisect_right(b, t + MAX_OFFSET_S)
        for u in b[lo:hi]:
            votes[round((u - t) / _STEP_S)] += 1
    if not votes:
        return None
    peak = max(votes, key=lambda k: votes[k - 1] + votes[k] + votes[k + 1])
    near = []
    for t in a:
        lo = bisect.bisect_left(b, t + (peak - 1.5) * _STEP_S)
        hi = bisect.bisect_right(b, t + (peak + 1.5) * _STEP_S)
        near.extend(u - t for u in b[lo:hi])
    return statistics.median(near) if near else peak * _STEP_S


def _align(a, b) -> Alignment | None:
    offset = _best_offset(a, b)
    if offset is None:
        return None
    share = _share(a, b, offset)
    baseline = sum(_share(a, b, offset + s) for s in _BASELINE_SHIFTS) / len(_BASELINE_SHIFTS)
    return Alignment(
        round(offset, 2), round(share, 3), round(baseline, 3), round(share - baseline, 3)
    )


def _stretch_lift(part, b) -> float:
    """How far a stretch of one track beats chance against the other at its own best offset."""
    offset = _best_offset(part, b)
    if offset is None:
        return 0.0
    chance = sum(_one_way(part, b, offset + s) for s in _BASELINE_SHIFTS) / len(_BASELINE_SHIFTS)
    return _one_way(part, b, offset) - chance


def align(a, b) -> Alignment:
    """How well two sorted lists of line start times match at their best constant offset."""
    a, b = list(a), list(b)
    whole = _align(a, b) or Alignment(0.0, 0.0, 0.0, 0.0)
    if whole.lift >= UNRELATED_LIFT or len(a) < _STRETCHES * 4:
        return whole
    size = len(a) // _STRETCHES
    stretches = [a[i * size : (i + 1) * size] for i in range(_STRETCHES)]
    matching = sum(_stretch_lift(part, b) >= STRETCH_LIFT for part in stretches)
    return Alignment(
        whole.offset_s, whole.share, whole.baseline, whole.lift, matching >= _MIN_STRETCHES
    )


def relation(alignment: Alignment) -> str:
    if alignment.lift >= AGREE_LIFT:
        if abs(alignment.offset_s) >= MISALIGNED_OFFSET_S:
            return OFFSET
        return AGREE  # up to the harmless offset, and the narrow band above it
    if alignment.lift < UNRELATED_LIFT and not alignment.piecewise:
        return UNRELATED
    return WEAK


def _witnesses(embedded: list[Track]) -> list[Track] | None:
    """The full embedded tracks when they tell one story; None when they contradict each other.

    A track with a fraction of the densest one's lines is signs or forced narrative: it
    can neither vouch for a sidecar nor speak against one.
    """
    most = max((track.lines for track in embedded), default=0)
    full = [track for track in embedded if track.lines > most * FAR_FEWER_RATIO]
    for a, b in combinations(full, 2):
        if relation(align(a.starts, b.starts)) in (UNRELATED, OFFSET):
            return None
    return full


def _against_embedded(sidecar: Track, witnesses: list[Track], duration_s: float | None):
    """``(vouched, verdict)`` of one sidecar against the video's embedded tracks."""
    found = [(track, align(sidecar.starts, track.starts)) for track in witnesses]
    kinds = [relation(alignment) for _track, alignment in found]
    if AGREE in kinds:
        return True, None
    densest, alignment = max(found, key=lambda pair: pair[0].lines)
    partial = _part_of(sidecar, densest, duration_s, alignment)
    if partial is not None:
        return False, partial
    foreign = [pair for pair in found if pair[0].language != sidecar.language]
    reference, alignment = (foreign or found)[0]
    if all(kind == UNRELATED for kind in kinds):
        evidence = [EVIDENCE_EMBEDDED]
        if len(foreign) < len(found):
            evidence.append(EVIDENCE_EMBEDDED_OWN)
        return False, Verdict(sidecar, reference, KIND_CONTENT, tuple(evidence), alignment)
    offsets = [a.offset_s for (_t, a), kind in zip(found, kinds, strict=True) if kind == OFFSET]
    if offsets and UNRELATED not in kinds and max(offsets) - min(offsets) <= _SAME_SHIFT_S:
        reference, alignment = next(
            pair for pair, kind in zip(found, kinds, strict=True) if kind == OFFSET
        )
        return False, Verdict(
            sidecar,
            reference,
            KIND_MISALIGNED,
            (EVIDENCE_EMBEDDED_OFFSET,),
            alignment,
            offset_s=round(-alignment.offset_s, 2),
        )
    return False, None


def _cues_past_end(track: Track, duration_s: float) -> int:
    return len(track.starts) - bisect.bisect_right(track.starts, duration_s + PAST_END_TOLERANCE_S)


def _part_of(part: Track, full: Track, duration_s: float | None, alignment: Alignment):
    """A verdict when ``part`` holds only a part of the dialogue ``full`` holds."""
    if part.lines <= full.lines * FAR_FEWER_RATIO and (
        not duration_s or part.lines / (duration_s / 60.0) < SPARSE_PER_MINUTE
    ):
        return Verdict(part, full, KIND_CONTENT, (EVIDENCE_FAR_FEWER,), alignment)
    if (
        duration_s
        and part.starts[-1] < duration_s * ENDS_EARLY_BEFORE
        and full.starts[-1] >= duration_s * _FULL_UNTIL
    ):
        return Verdict(part, full, KIND_CONTENT, (EVIDENCE_ENDS_EARLY,), alignment)
    return None


def _incomplete(a: Track, b: Track, duration_s: float | None, alignment: Alignment):
    """The side of a pair that holds only a part of the dialogue, as a verdict."""
    return _part_of(a, b, duration_s, alignment) or _part_of(b, a, duration_s, alignment)


def _by_length(a: Track, b: Track, duration_s: float | None, alignment: Alignment, kind: str):
    """Of two sidecars that disagree: the one whose lines start after the video ended."""
    if not duration_s:
        return None
    past_a, past_b = _cues_past_end(a, duration_s), _cues_past_end(b, duration_s)
    if kind == OFFSET:
        # ``a + offset`` meets ``b``: with a positive offset ``b`` is the late one.
        late, other, past, other_past = (
            (b, a, past_b, past_a) if alignment.offset_s > 0 else (a, b, past_a, past_b)
        )
        if past and not other_past:
            return Verdict(
                late,
                other,
                KIND_MISALIGNED,
                (EVIDENCE_SIDECAR_OFFSET, EVIDENCE_PAST_END),
                alignment,
                offset_s=round(abs(alignment.offset_s), 2),
            )
        return None
    for track, other, past, other_past in ((a, b, past_a, past_b), (b, a, past_b, past_a)):
        if past >= MIN_CUES_PAST_END and not other_past:
            return Verdict(
                track, other, KIND_CONTENT, (EVIDENCE_SIDECARS, EVIDENCE_PAST_END), alignment
            )
    return None


def _by_twin(a: Track, b: Track, alignment: Alignment):
    """Of two unrelated sidecars: the one that also lies next to another episode."""
    if bool(a.twin_of) == bool(b.twin_of):
        return None
    twin, other = (a, b) if a.twin_of else (b, a)
    return Verdict(twin, other, KIND_CONTENT, (EVIDENCE_SIDECARS, EVIDENCE_TWIN), alignment)


def judge_video(
    sidecars: list[Track], embedded: list[Track], duration_s: float | None
) -> tuple[list[Verdict], int]:
    """``(verdicts, unclear)`` for one video.

    A verdict names the culprit and the evidence. ``unclear`` counts disagreements no
    witness could attribute; they are never reported as findings.
    """
    readable = [s for s in sidecars if s.starts]
    sidecars = [s for s in readable if not s.typeset_heavy]
    embedded = [e for e in embedded if e.starts and not e.typeset_heavy]
    verdicts: dict[str, Verdict] = {}
    vouched: set[str] = set()
    unclear = 0

    # A sidecar that shares its timing with another one (a typeset-heavy one included,
    # in stretches too) is not alone against the track: the track may be the odd one.
    related = [(a, b, align(a.starts, b.starts)) for a, b in combinations(readable, 2)]
    agreeing, akin = set(), set()
    for a, b, alignment in related:
        kind = relation(alignment)
        if kind == AGREE:
            agreeing.update((a.path, b.path))
        if kind != UNRELATED:
            akin.update((a.path, b.path))
    pairs = [(a, b, x) for a, b, x in related if not (a.typeset_heavy or b.typeset_heavy)]

    witnesses = _witnesses(embedded)
    odd_track = False
    for sidecar in sidecars if witnesses else ():
        is_vouched, verdict = _against_embedded(sidecar, witnesses, duration_s)
        if is_vouched:
            vouched.add(sidecar.path)
        elif verdict is not None and sidecar.path in (
            akin if verdict.kind == KIND_CONTENT else agreeing
        ):
            odd_track = True
        elif verdict is not None:
            verdicts[sidecar.path] = verdict

    unclear += odd_track or (witnesses is None and bool(sidecars))

    for a, b, alignment in pairs:
        if a.path in verdicts or b.path in verdicts:
            continue  # the embedded track already explains this pair
        kind = relation(alignment)
        verdict = _incomplete(a, b, duration_s, alignment)
        if verdict is None and kind in (OFFSET, UNRELATED):
            verdict = _by_length(a, b, duration_s, alignment, kind)
            if verdict is None and kind == UNRELATED:
                verdict = _by_twin(a, b, alignment)
            if verdict is None or verdict.culprit.path in vouched:
                unclear += 1
                continue
        if verdict is not None and verdict.culprit.path not in vouched:
            verdicts[verdict.culprit.path] = verdict
    return list(verdicts.values()), unclear
