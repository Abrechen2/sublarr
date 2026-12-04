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

A sidecar is also compared with an embedded text track of another language when the
video has no sidecar in that language (prod 2026-12: E01 held a ``.de.ass`` while its
embedded English track belonged to the episode). The track is extracted to a
temporary file, never into the library, and its start times are cached by the video's
mtime and size; one request extracts at most ``MAX_EMBEDDED_EXTRACTS`` tracks. The
requeue only ever acts on the sidecar side.
"""

from __future__ import annotations

import bisect
import logging
import os
import threading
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
#: Dialogue lines kept per embedded track for the text tiebreaker.
HEAD_LINES = 30
#: Embedded tracks extracted (ffmpeg) in one request; later requests continue from the cache.
MAX_EMBEDDED_EXTRACTS = 40
#: Remembered embedded tracks; the caches are dropped when they grow past this.
_CACHE_LIMIT = 20000

SOURCE_SIDECAR = "sidecar"
SOURCE_EMBEDDED = "embedded"

_streams_cache: dict[tuple[str, int, int], list[dict]] = {}
#: ``(start times, first dialogue lines)`` of an embedded track; the lines feed the text tiebreaker.
_starts_cache: dict[tuple[str, int, int, int], tuple[list[float], list[str]] | None] = {}
_cache_lock = threading.Lock()


def clear_embedded_cache() -> None:
    with _cache_lock:
        _streams_cache.clear()
        _starts_cache.clear()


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
    #: Where side B came from: ``sidecar`` or ``embedded`` (a track of the video, then
    #: ``sidecar_b`` is empty and ``stream_b`` is its subtitle-stream index).
    source_b: str = SOURCE_SIDECAR
    stream_b: int | None = None
    #: Only set by the optional text tiebreaker (``services.agreement_text_check``).
    text_check: dict | None = None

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


def _finding(video, lang_a, path_a, a, lang_b, path_b, b, **extra) -> AgreementFinding | None:
    result = agreement(a, b, with_offset=True)
    if result.lift >= MIN_LIFT:
        return None
    return AgreementFinding(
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
        **extra,
    )


def _video_stamp(video: str) -> tuple[str, int, int] | None:
    try:
        st = os.stat(video)
    except OSError:
        return None
    return video, st.st_mtime_ns, st.st_size


def _text_streams(stamp: tuple[str, int, int]) -> list[dict]:
    """The video's subtitle streams (text codecs, not forced), cached by mtime and size."""
    from services.subtitle_health.raw_io import is_text_codec, list_subtitle_streams

    with _cache_lock:
        if stamp in _streams_cache:
            return _streams_cache[stamp]
    streams = [
        s
        for s in list_subtitle_streams(stamp[0])
        if is_text_codec(s["codec"]) and not s.get("forced")
    ]
    with _cache_lock:
        if len(_streams_cache) >= _CACHE_LIMIT:
            _streams_cache.clear()
        _streams_cache[stamp] = streams
    return streams


def _embedded_starts(stamp: tuple[str, int, int], stream: dict, budget: list[int]):
    """Dialogue start times of one embedded track, or None (unreadable, short, over budget)."""
    from services.subtitle_health.raw_io import extract_track_raw

    key = (*stamp, stream["sub_index"])
    with _cache_lock:
        if key in _starts_cache:
            return _starts_cache[key]
    if budget[0] <= 0:
        return None  # left for the next request; not cached
    budget[0] -= 1
    starts = None
    try:
        from subtitle_dialogue import dialogue_events

        found = dialogue_events(extract_track_raw(stamp[0], stream["sub_index"], stream["codec"]))
        if found and len(found) >= MIN_LINES:
            starts = ([e[0] / 1000.0 for e in found], [e[2] for e in found[:HEAD_LINES]])
    except Exception as exc:  # noqa: BLE001 — an unreadable track is no verdict
        logger.debug(
            "language-agreement audit: track %s of %s: %s", stream["sub_index"], stamp[0], exc
        )
    with _cache_lock:
        if len(_starts_cache) >= _CACHE_LIMIT:
            _starts_cache.clear()
        _starts_cache[key] = starts
    return starts


def _embedded_by_language(
    video: str, skip: set[str], budget: list[int]
) -> dict[str, tuple[int, list[float]]]:
    """``{language: (stream index, start times)}`` of the text tracks in languages not in ``skip``.

    One track per language: the first one that is not forced and holds enough dialogue.
    """
    from config_language_data import normalize_language_code

    stamp = _video_stamp(video)
    if stamp is None:
        return {}
    found: dict[str, tuple[int, list[float]]] = {}
    for stream in _text_streams(stamp):
        if not stream.get("lang") or stream["lang"] == "und":
            continue
        lang = normalize_language_code(stream["lang"])
        if lang in skip or lang in found:
            continue
        cached = _embedded_starts(stamp, stream, budget)
        if cached:
            found[lang] = (stream["sub_index"], cached[0])
    return found


def embedded_head(video: str, stream_index: int) -> list[str]:
    """First dialogue lines of an embedded track already extracted by this process."""
    stamp = _video_stamp(video)
    with _cache_lock:
        cached = _starts_cache.get((*stamp, stream_index)) if stamp else None
    return cached[1] if cached else []


def _findings_for(video: str, budget: list[int] | None = None) -> list[AgreementFinding]:
    sidecars = _full_sidecars_by_language(video)
    out = []
    for (lang_a, (path_a, a)), (lang_b, (path_b, b)) in combinations(sorted(sidecars.items()), 2):
        finding = _finding(video, lang_a, path_a, a, lang_b, path_b, b)
        if finding:
            out.append(finding)
    if sidecars and budget is not None:
        try:
            embedded = _embedded_by_language(video, set(sidecars), budget)
        except Exception as exc:  # noqa: BLE001 — no probe, no embedded comparison
            logger.debug("language-agreement audit: no embedded tracks for %s: %s", video, exc)
            embedded = {}
        for lang_a, (path_a, a) in sorted(sidecars.items()):
            for lang_b, (index, b) in sorted(embedded.items()):
                finding = _finding(
                    video,
                    lang_a,
                    path_a,
                    a,
                    lang_b,
                    "",
                    b,
                    source_b=SOURCE_EMBEDDED,
                    stream_b=index,
                )
                if finding:
                    out.append(finding)
    return out


def scan_language_agreement(
    language: str | None = None,
    max_extracts: int = MAX_EMBEDDED_EXTRACTS,
    *,
    text_check: bool = False,
    translate=None,
    progress=None,
    should_stop=None,
) -> list[AgreementFinding]:
    """Pairs of languages that do not time-match, over every video of the library (not only the wanted ones).

    Sidecars are also compared with embedded tracks; at most ``max_extracts`` tracks
    are extracted per call, the rest is picked up by the next call from the cache.
    Every language pair is judged by timing alone. ``text_check`` adds the optional
    translation tiebreaker to the borderline findings (see ``agreement_text_check``);
    ``translate`` replaces the configured backend (tests). ``progress(done, total)`` and
    ``should_stop()`` are the background job's hooks (``services.audit_jobs``): every
    sidecar of the library is read, which takes minutes on a NAS.
    """
    from services.library_videos import library_videos

    videos = sorted({v for vs in library_videos().values() for v in vs})
    findings: list[AgreementFinding] = []
    budget = [max_extracts]
    for done, video in enumerate(videos, 1):
        if should_stop is not None and should_stop():
            break
        try:
            for finding in _findings_for(video, budget):
                if language and language not in (finding.language_a, finding.language_b):
                    continue
                findings.append(finding)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the audit
            logger.warning("language-agreement audit: skipped %s: %s", video, exc)
        if progress is not None:
            progress(done, len(videos))
    if text_check:
        from services.agreement_text_check import annotate

        findings = annotate(findings, translate=translate)
    return findings


#: Embedded tracks a requeue may extract per picked video (normally all cached by the scan).
_REQUEUE_EXTRACTS_PER_VIDEO = 8


def _library_videos_among(videos: set[str]) -> list[str]:
    """Those of ``videos`` the library lists, asked per folder (never the whole library)."""
    from services.library_videos import iter_library_videos

    known: set[str] = set()
    for folder in sorted({os.path.dirname(video) for video in videos}):
        known.update(v.path for v in iter_library_videos(path=folder) if v.path in videos)
    return sorted(known)


def requeue_findings(chosen: list[tuple[str, str]]) -> int:
    """Trash the picked language's sidecar of each (video, language) and search again.

    Only pairs the audit still reports count, so the request cannot name an arbitrary
    file. That is re-checked on the picked videos alone: a full library scan inside the
    request was slow, and its embedded-track budget could drop picks without a word.
    The file goes to the restorable subtitle trash: a sidecar that stays counts as the
    language's subtitle for the scanner, so the search would never be asked for
    another one.
    """
    from services.sidecar_trash import trash_batch
    from services.suspect_sidecars import requeue_videos

    videos = _library_videos_among({video for video, _language in chosen})
    budget = [len(videos) * _REQUEUE_EXTRACTS_PER_VIDEO]
    paths: dict[tuple[str, str], str] = {}
    for video in videos:
        try:
            findings = _findings_for(video, budget)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the others
            logger.warning("language-agreement audit: skipped %s: %s", video, exc)
            continue
        for f in findings:
            paths[(f.video, f.language_a)] = f.sidecar_a
            if f.source_b == SOURCE_SIDECAR:  # an embedded track is never touched
                paths[(f.video, f.language_b)] = f.sidecar_b
    wanted = sorted({pair for pair in chosen if pair in paths})
    moved = set(trash_batch([paths[pair] for pair in wanted]))
    pairs = [pair for pair in wanted if paths[pair] in moved]
    if pairs:
        requeue_videos(pairs)
    logger.info("language-agreement audit: %d of %d chosen requeued", len(pairs), len(chosen))
    return len(pairs)
