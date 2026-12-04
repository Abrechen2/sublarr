"""Find episodes whose subtitles in two languages do not time-match.

Prod 2026-12: Clevatess S02 had season-1 subtitles saved for its episodes; the name
check cannot see a file whose name looks right. Its times do give it away: the
lines of a subtitle from another episode fall where the other language has none.

For every wanted video the dialogue start times of each pair of full sidecars are
compared. ``lift`` is how much better the pair matches than chance (one track moved
by several seconds). Two translations of one episode lift high even when they split
lines differently; another episode, or a constant shift of several seconds, lifts
near zero. The audit reads only; the requeue searches the language the user picked
again; the file goes to the restorable trash.
"""

from __future__ import annotations

import bisect
import logging
from dataclasses import asdict, dataclass
from itertools import combinations

logger = logging.getLogger(__name__)

TOLERANCE_S = 0.6
#: A pair whose match beats the by-chance level by less than this does not time-match.
MIN_LIFT = 0.15
#: Shifts (seconds) of one track that stand for "no relation": the match left at those
#: is what chance gives for this density of lines.
_BASELINE_SHIFTS = (-30.0, -21.0, -13.0, -8.0, 8.0, 13.0, 21.0, 30.0)
#: Shifts tried when looking for a constant offset between two tracks of one episode.
_SEARCH_SHIFTS = tuple(x / 4 for x in range(-80, 81) if x != 0)
#: Fewer dialogue lines than this say too little about an episode.
MIN_LINES = 60


@dataclass(frozen=True)
class Agreement:
    share: float
    baseline: float
    lift: float
    offset_s: float | None


@dataclass(frozen=True)
class AgreementFinding:
    video: str
    language_a: str
    language_b: str
    sidecar_a: str
    sidecar_b: str
    share: float
    baseline: float
    lift: float
    offset_s: float | None
    lines_a: int
    lines_b: int

    def as_dict(self) -> dict:
        return asdict(self)


def _one_way(a: list[float], b: list[float], shift: float) -> float:
    hits = 0
    for t in a:
        t += shift
        i = bisect.bisect_left(b, t)
        near = min(
            (abs(t - b[j]) for j in (i - 1, i) if 0 <= j < len(b)),
            default=float("inf"),
        )
        hits += near <= TOLERANCE_S
    return hits / len(a) if a else 0.0


def _share(a: list[float], b: list[float], shift: float = 0.0) -> float:
    """Share of lines that have a line of the other track within the tolerance.

    The smaller of both directions, so a sparse track cannot match a dense one by
    chance.
    """
    return min(_one_way(a, b, shift), _one_way(b, a, -shift))


def agreement(a: list[float], b: list[float], *, with_offset: bool = False):
    """How much better two sorted lists of line start times match than chance, 0..1.

    ``lift`` is the match at shift 0 minus the match the same tracks give when one
    is moved by several seconds. Two tracks of one episode lift high even when they
    split lines differently; another episode, or a constant shift, lifts near zero.
    With ``with_offset`` an :class:`Agreement` is returned, carrying the constant
    shift (seconds to add to ``a``) when one makes the tracks match.
    """
    share = _share(a, b)
    baseline = sum(_share(a, b, s) for s in _BASELINE_SHIFTS) / len(_BASELINE_SHIFTS)
    lift = share - baseline
    if not with_offset:
        return lift
    offset = None
    if lift < MIN_LIFT:
        best = max(_SEARCH_SHIFTS, key=lambda s: _share(a, b, s))
        if _share(a, b, best) - baseline >= MIN_LIFT:
            offset = best
    return Agreement(share=share, baseline=baseline, lift=lift, offset_s=offset)


def _starts(path: str) -> list[float] | None:
    from subtitle_dialogue import dialogue_starts

    try:
        with open(path, "rb") as fh:
            return dialogue_starts(fh.read())
    except OSError:
        return None


def _full_sidecars_by_language(video: str) -> dict[str, tuple[str, list[float]]]:
    from config_language_data import normalize_language_code
    from services.sidecar_scan import scan_subtitle_sidecars

    best: dict[str, tuple[str, list[float]]] = {}
    for sidecar in scan_subtitle_sidecars(video):
        if sidecar.get("modifier") or not sidecar.get("language") or sidecar.get("combined"):
            continue
        starts = _starts(sidecar["path"])
        if not starts or len(starts) < MIN_LINES:
            continue
        lang = normalize_language_code(sidecar["language"])
        if lang not in best or len(starts) > len(best[lang][1]):
            best[lang] = (sidecar["path"], starts)
    return best


def _findings_for(video: str) -> list[AgreementFinding]:
    sidecars = _full_sidecars_by_language(video)
    out = []
    for (lang_a, (path_a, a)), (lang_b, (path_b, b)) in combinations(sorted(sidecars.items()), 2):
        result = agreement(a, b, with_offset=True)
        if result.lift < MIN_LIFT:
            out.append(
                AgreementFinding(
                    video=video,
                    language_a=lang_a,
                    language_b=lang_b,
                    sidecar_a=path_a,
                    sidecar_b=path_b,
                    share=round(result.share, 3),
                    baseline=round(result.baseline, 3),
                    lift=round(result.lift, 3),
                    offset_s=result.offset_s,
                    lines_a=len(a),
                    lines_b=len(b),
                )
            )
    return out


def scan_language_agreement(language: str | None = None) -> list[AgreementFinding]:
    """Pairs of languages that do not time-match, over every wanted video."""
    from db.models.core import WantedItem
    from extensions import db

    videos = sorted({fp for (fp,) in db.session.query(WantedItem.file_path).distinct()})
    findings: list[AgreementFinding] = []
    for video in videos:
        try:
            for finding in _findings_for(video):
                if language and language not in (finding.language_a, finding.language_b):
                    continue
                findings.append(finding)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the audit
            logger.warning("language-agreement audit: skipped %s: %s", video, exc)
    return findings


def requeue_findings(chosen: list[tuple[str, str]]) -> int:
    """Trash the picked language's sidecar of each (video, language) and search again.

    Only pairs the audit still reports count, so the request cannot name an arbitrary
    file. The file goes to the restorable subtitle trash: a sidecar that stays counts
    as the language's subtitle for the scanner, so the search would never be asked for
    another one.
    """
    from services.sidecar_trash import trash_batch
    from services.suspect_sidecars import requeue_videos

    paths: dict[tuple[str, str], str] = {}
    for f in scan_language_agreement():
        paths[(f.video, f.language_a)] = f.sidecar_a
        paths[(f.video, f.language_b)] = f.sidecar_b
    wanted = sorted({pair for pair in chosen if pair in paths})
    moved = set(trash_batch([paths[pair] for pair in wanted]))
    pairs = [pair for pair in wanted if paths[pair] in moved]
    if pairs:
        requeue_videos(pairs)
    logger.info("language-agreement audit: %d of %d chosen requeued", len(pairs), len(chosen))
    return len(pairs)
