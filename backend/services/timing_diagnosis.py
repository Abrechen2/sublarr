"""Find a stable timeline mapping using dialogue start times only.

A proposal is always expressed in seconds of candidate time. It is not
permission to rewrite a file. In particular cuts and clock changes require
a preview, even if they explain every line.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from math import isfinite
from statistics import median

MIN_CUES = 40
MAX_CUES = 6000
MAX_OFFSET_S = 120.0
REVIEW_OFFSET_S = 180.0
_TOLERANCE = 0.30
_BUCKET = 0.2
_CLOCK_RATIOS = (25 / 24, 25 * 1001 / 24000, 1001 / 1000)
_MIN_RUN = 10


@dataclass(frozen=True)
class Diagnosis:
    kind: str
    # (first candidate start, clock scale, shift), reference = candidate * scale + shift
    segments: tuple[tuple[float, float, float], ...] = ()
    match: float = 0.0
    # Candidate starts either side of an unconfirmed cut. Never publish a map for these.
    review_starts: tuple[float, ...] = ()


@dataclass(frozen=True)
class _Fit:
    shift: float
    # One vote per candidate and per reference line. Values are measured shifts.
    hits: dict[int, float]


def _matches(ref, times, shift):
    hits = {}
    last = -1
    for i, t in enumerate(times):
        target = t + shift
        j = bisect_left(ref, target, last + 1)
        if j - 1 > last and (j == len(ref) or target - ref[j - 1] <= ref[j] - target):
            j -= 1
        if j < len(ref) and abs(ref[j] - target) <= _TOLERANCE:
            hits[i] = ref[j] - t
            last = j
    return hits


def _fits(ref, times, limit, count):
    # Vote on a bounded sample across the film. Evaluate the strongest
    # distinct peaks against *every* line, including short opening scenes.
    votes: Counter[int] = Counter()
    for t in times[:: max(1, len(times) // 200)]:
        lo, hi = bisect_left(ref, t - limit), bisect_right(ref, t + limit)
        votes.update(round((r - t) / _BUCKET) for r in ref[lo:hi])
    fits: list[_Fit] = []
    for bucket, _ in votes.most_common(24):
        shift = bucket * _BUCKET
        if any(abs(shift - p.shift) <= 2 * _TOLERANCE for p in fits):
            continue
        hits = _matches(ref, times, shift)
        if not hits:
            continue
        shift = round(median(hits.values()), 3)
        if abs(shift) <= limit:
            fits.append(_Fit(shift, _matches(ref, times, shift)))
        if len(fits) == count:
            break
    return sorted(fits, key=lambda p: len(p.hits), reverse=True)


def _stable(fit, start, end):
    """The first and last scenes must agree too, not just most of the file."""
    width = max(_MIN_RUN, min(32, (end - start) // 8))
    for pos in range(start, end - width + 1, max(1, width // 2)):
        if sum(i in fit.hits for i in range(pos, pos + width)) < width * 0.45:
            return False
    for pos in (start, end - width):
        local = [fit.hits[i] for i in range(pos, pos + width) if i in fit.hits]
        if len(local) < width * 0.5 or abs(median(local) - fit.shift) > 0.18:
            return False
    return True


def _anchored(first: int, left: _Fit, right: _Fit, times: list[float]) -> bool:
    """A strong scene fit cannot decide which side a missing line belongs to."""
    for i, own, other in ((first - 1, left, right), (first, right, left)):
        if i not in own.hits:
            return False
        if i in other.hits:
            # At subtitle frame precision either placement could be correct.
            if abs(other.hits[i] - other.shift) <= abs(own.hits[i] - own.shift) + 0.04:
                return False
    # Matches are unique within each fit, but the two fits are independent.
    return times[first] + right.hits[first] > times[first - 1] + left.hits[first - 1] + 1e-6


def _cut(times, fits):
    """Find a change of offset. Each transition costs seven independent matches.

    Track the best path ending in each offset. The penalty prevents a drift
    or accidental matches from being turned into a staircase of corrections.
    """
    if len(fits) < 2 or len(fits[0].hits) < len(times) * 0.25:
        return None
    scores = [0] * len(fits)
    paths = [[(0, f)] for f in fits]
    for i in range(len(times)):
        best = scores.index(max(scores))
        switch = scores[best] - 7
        for j, fit in enumerate(fits):
            if scores[j] < switch and times[i] + fit.shift > times[i - 1] + fits[best].shift:
                scores[j] = switch
                paths[j] = [*paths[best], (i, fit)]
            if i in fit.hits:
                # A line near the cut may coincide with either scene.
                # Prefer the closer match over the earliest possible switch.
                scores[j] += 1 - abs(fit.hits[i] - fit.shift)
    path = paths[scores.index(max(scores))]
    if not 2 <= len(path) <= 4:
        return None
    total = 0
    segments: list[tuple[float, float, float]] = []
    for j, (first, fit) in enumerate(path):
        end = path[j + 1][0] if j + 1 < len(path) else len(times)
        hits = sum(i in fit.hits for i in range(first, end))
        if end - first < _MIN_RUN or hits < (end - first) * 0.65 or not _stable(fit, first, end):
            return None
        if j and times[first] + fit.shift <= times[first - 1] + segments[-1][2]:
            return None
        segments.append((times[first] if j else 0.0, 1.0, fit.shift))
        total += hits
    # Keep the cut veto against global shifts even if the exact transition
    # cannot be located. Falling through to a majority fit would move both scenes.
    review = []
    for (_, left), (first, right) in zip(path, path[1:]):
        if not _anchored(first, left, right, times):
            # Include the nearest confirmed line on each side so the preview
            # can compare real speech either side of an unanchored cue.
            before = max(i for i in left.hits if i < first)
            after = min(i for i in right.hits if i >= first)
            review.extend(times[i] for i in sorted({before, first - 1, first, after}))
    return Diagnosis(
        "cut", () if review else tuple(segments), round(total / len(times), 3), tuple(review)
    )


def _edge_review(ref, times, fit, limit):
    """A brief opening or ending can be too short to fit a separate segment.

    A second peak may not even rank in the top six across the entire film.
    Recheck weak edges locally. Eight cues can veto a bulk edit but never
    justify shifting a scene on their own.
    """
    for start in (0, len(times) - 8):
        if sum(i in fit.hits for i in range(start, start + 8)) >= 4:
            continue
        edge = times[start : start + 8]
        for local in _fits(ref, edge, limit, 2):
            if len(local.hits) < 7 or abs(local.shift - fit.shift) <= 2 * _TOLERANCE:
                continue
            if median(abs(hit - local.shift) for hit in local.hits.values()) <= 0.12:
                return (edge[0], edge[-1])
    return ()


def _clocks(ref, times):
    # Test common conversions before a custom clock. A duration ratio only
    # nominates a candidate. Missing lines and credits can skew both ends.
    span = times[-1] - times[0]
    ratios = [r for f in _CLOCK_RATIOS for r in (f, 1 / f)]
    for ratio in ratios:
        if abs(ratio - 1) * span > 0.35:
            yield ratio

    # A missing line at either end changes the apparent duration. Try a
    # few neighbouring anchors and rank them on a sample of the interior.
    sample = times[:: max(1, len(times) // 40)]
    anchors = [(t, ref[0]) for t in times[:3]] + [(times[0], t) for t in ref[1:3]]
    tails = [(t, ref[-1]) for t in times[-3:]] + [(times[-1], t) for t in ref[-3:-1]]
    best_hits = 0
    best_ratio = 1.0
    for start, first in anchors:
        for end, last in tails:
            ratio = (last - first) / (end - start)
            if 0.9 <= ratio <= 1.1 and abs(ratio - 1) * span > 0.35:
                hits = _matches(ref, [t * ratio for t in sample], first - start * ratio)
                if len(hits) > best_hits:
                    best_hits = len(hits)
                    best_ratio = ratio
    if best_hits >= 0.5 * len(sample):
        yield best_ratio


def analyse(reference, candidate, limit=MAX_OFFSET_S) -> Diagnosis | None:
    for lines in (reference, candidate):
        if not MIN_CUES <= len(lines) <= MAX_CUES:
            return None
        if any(not isfinite(t) or abs(t) > 86400 for t in lines):
            return None
        if any(a >= b for a, b in zip(lines, lines[1:])):
            return None
        # Thousands of events packed into a short interval are not dialogue.
        if len(lines) > 500 and any(b - a < 400 for a, b in zip(lines, lines[500:])):
            return None

    size = len(candidate)
    shorter = min(size, len(reference))
    longer = max(size, len(reference))
    fits = _fits(reference, candidate, limit, 6)

    def reliable(proposals):
        if not proposals:
            return False
        hits = len(proposals[0].hits)
        return (
            hits >= 0.6 * shorter
            and hits >= 0.5 * longer
            and (len(proposals) == 1 or hits - len(proposals[1].hits) >= 0.12 * shorter)
            and _stable(proposals[0], 0, size)
        )

    match = round(len(fits[0].hits) / shorter, 3) if fits else 0.0
    # A short second scene can be hidden even in a 90% global match.
    cut = _cut(candidate, fits)
    if cut is not None:
        return cut
    if reliable(fits):
        review = _edge_review(reference, candidate, fits[0], limit)
        if review:
            return Diagnosis("cut", match=match, review_starts=review)
        shift = fits[0].shift
        kind = "aligned" if abs(shift) <= 0.5 else "offset"
        return Diagnosis(kind, ((0.0, 1.0, shift),), match)

    # Similar frame rates can match the very same cues on short videos.
    # Compare timing errors as well as coverage, independent of trial order.
    clocks = []
    for ratio in _clocks(reference, candidate):
        scaled = [t * ratio for t in candidate]
        proposals = _fits(reference, scaled, limit, 2)
        if reliable(proposals):
            best = proposals[0]
            error = median(abs(shift - best.shift) for shift in best.hits.values())
            clocks.append((len(best.hits), -error, ratio, best.shift))
    if clocks:
        count, accuracy, ratio, shift = max(clocks)
        # Noisy endpoint estimates overfit individual cues. Prefer a standard
        # clock when it explains essentially the same lines just as well.
        standard = [
            item
            for item in clocks
            if any(item[2] in (f, 1 / f) for f in _CLOCK_RATIOS)
            and item[0] >= count - max(1, shorter * 0.01)
            and item[1] >= accuracy - 0.035
        ]
        if standard:
            count, _, ratio, shift = max(standard)
        return Diagnosis("drift", ((0.0, ratio, shift),), round(count / shorter, 3))

    return Diagnosis("mismatch" if match < 0.35 else "uncertain", (), match)
