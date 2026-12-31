"""Find the subtitle of an episode that does not belong to it, and say which file it is.

Prod 2026-12: Clevatess S02 had season-1 subtitles saved for its episodes; the name
check cannot see a file whose name looks right. Its times do give it away: the
lines of a subtitle from another episode fall where the video does not speak.

The first version compared every pair of sidecars and reported each pair that did
not time-match: 782 findings on 19 008 videos, and 1 of 40 sampled was a fault of
the flagged file. Two releases differ by a second, split lines differently or carry
typesetting, and of two files that really disagree the timing cannot name the wrong
one. A finding now needs a witness from the video (``services.agreement_evidence``):

* an embedded text track of any language — a sidecar that matches none of them at
  any offset is ``wrong_episode_or_content``, one that matches at a constant shift
  of seconds is ``misaligned`` (prod 2026-12: E01 held a ``.de.ass`` while its
  embedded English track belonged to the episode);
* the video's length — of two sidecars that disagree, the one whose lines start
  after the video ended, or that holds a fraction of the dialogue;
* the same dialogue next to another episode of the series;
* for a sidecar in the language of Sonarr's synopses, the synopsis of another episode
  of the season that its dialogue reads like far better than its own
  (``services.synopsis_witness``): the one witness a lone sidecar can have.

Every finding carries ``culprit`` (the sidecar the evidence names), ``kind`` and
``evidence``. A disagreement without a witness is only counted (``unclear``). The
audit reads only; nothing is ever acted on by itself. The requeue takes the culprits
the user picked, moves them to the restorable trash and searches the language again.

Embedded tracks are extracted to a temporary file, never into the library, and cached
(``services.agreement_tracks``). A pass extracts at most ``max_extracts`` tracks, the
videos whose sidecars disagree first; a video whose tracks are still unread has no
verdict yet and is counted as ``pending`` for the next pass.
"""

from __future__ import annotations

import bisect
import logging
import os
from dataclasses import asdict, dataclass, field, replace
from itertools import combinations

from services import agreement_tracks as tracks
from services.agreement_evidence import AGREE, AGREE_LIFT, Verdict, align, judge_video, relation
from services.agreement_tracks import MIN_LINES, embedded_head  # noqa: F401 — used by callers

logger = logging.getLogger(__name__)

TOLERANCE_S = 0.6
#: Legacy measure (``agreement``): a pair whose match at shift 0 beats the by-chance
#: level by less than this does not time-match. Still used by the duplicate audit.
MIN_LIFT = 0.15
#: Shifts (seconds) of one track that stand for "no relation": the match left at those
#: is what chance gives for this density of lines.
_BASELINE_SHIFTS = (-30.0, -21.0, -13.0, -8.0, 8.0, 13.0, 21.0, 30.0)
#: Shifts tried when looking for a constant offset between two tracks of one episode.
_SEARCH_SHIFTS = tuple(x / 4 for x in range(-80, 81) if x != 0)
#: Embedded tracks extracted (ffmpeg) by one plain call; later calls continue from the cache.
MAX_EMBEDDED_EXTRACTS = 40
#: The same for one pass of the background job (about ten seconds per track on a NAS).
JOB_EMBEDDED_EXTRACTS = 1000

SOURCE_SIDECAR = "sidecar"
SOURCE_EMBEDDED = "embedded"
#: Side B is the synopsis of another episode (``synopsis`` says which).
SOURCE_SYNOPSIS = "synopsis"


def clear_embedded_cache() -> None:
    tracks.clear_cache()


@dataclass(frozen=True)
class Agreement:
    share: float
    baseline: float
    lift: float
    offset_s: float | None


@dataclass(frozen=True)
class AgreementFinding:
    """One sidecar the evidence names. Side A is the culprit, side B what it was held against."""

    video: str
    language_a: str
    language_b: str
    sidecar_a: str
    sidecar_b: str
    share: float
    baseline: float
    lift: float
    #: How late the culprit is against side B (``misaligned`` only).
    offset_s: float | None
    lines_a: int
    lines_b: int
    #: Where side B came from: ``sidecar`` or ``embedded`` (a track of the video, then
    #: ``sidecar_b`` is empty and ``stream_b`` is its subtitle-stream index).
    source_b: str = SOURCE_SIDECAR
    stream_b: int | None = None
    #: Only set by the optional text tiebreaker (``services.agreement_text_check``).
    text_check: dict | None = None
    #: ``wrong_episode_or_content`` or ``misaligned``.
    kind: str = ""
    #: The sidecar the evidence names (always ``sidecar_a``).
    culprit: str = ""
    #: Evidence codes, see ``services.agreement_evidence``.
    evidence: tuple[str, ...] = ()
    #: The other episode's video that holds the same dialogue (twin evidence only).
    twin_of: str = ""
    duration_s: float | None = None
    #: The culprit file as the scan saw it: a requeue acts only on this exact file.
    # A string: a nanosecond timestamp exceeds 2**53, which JavaScript cannot hold as a number.
    culprit_mtime_ns: str | None = None
    culprit_size: int | None = None
    #: Synopsis evidence only: ``episode`` and ``own`` (the culprit's episode and its
    #: score), ``other_episode``, ``other_video`` and ``other`` (the episode it reads like).
    synopsis: dict | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class AgreementScan:
    findings: list[AgreementFinding] = field(default_factory=list)
    #: Disagreements no witness could attribute: counted, never listed, never actionable.
    unclear: int = 0
    #: Videos without a verdict yet: their embedded tracks are read by a later pass.
    pending: int = 0
    #: Videos judged (those with at least one full sidecar).
    videos: int = 0
    cancelled: bool = False

    def as_dict(self) -> dict:
        return {
            "count": len(self.findings),
            "findings": [f.as_dict() for f in self.findings],
            "unclear": self.unclear,
            "pending": self.pending,
            "videos": self.videos,
            "cancelled": self.cancelled,
        }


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


def _embedded_by_language(
    video: str, skip: set[str], budget: list[int]
) -> dict[str, tuple[int, list[float]]]:
    """``{language: (stream index, start times)}`` of the text tracks in languages not in ``skip``.

    One track per language: the first one that is not forced and holds enough dialogue.
    """
    found: dict[str, tuple[int, list[float]]] = {}
    for track in tracks.embedded_tracks(video, budget)[0]:
        if track.language != "und" and track.language not in skip | set(found):
            found[track.language] = (track.stream, list(track.starts))
    return found


def already_aligned(sidecar: str, video: str) -> bool:
    """Check unshifted dialogue before trusting a large estimated sync shift."""
    starts = _starts(sidecar)
    if not starts or len(starts) < MIN_LINES:
        return False
    embedded, pending = tracks.embedded_tracks(video, [6])
    if any(agreement(starts, list(t.starts)) >= MIN_LIFT for t in embedded):
        return True
    if pending:
        # Keep the file and let the existing retry pick up the cached tracks.
        raise RuntimeError("Embedded dialogue check incomplete")
    if embedded:
        return False

    # A remux can leave no embedded text. Require stronger evidence from
    # another language that predates this download, never its own translation.
    from config_language_data import normalize_language_code
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(sidecar)
    if not parsed or not parsed.language:
        return False
    language = normalize_language_code(parsed.language)
    downloaded = os.path.getmtime(sidecar)
    for other in tracks.sidecar_tracks(video):
        if other.language in (language, "und") or os.path.getmtime(other.path) >= downloaded:
            continue
        if agreement(starts, list(other.starts)) >= AGREE_LIFT:
            return True
    return False


def _duration(video: str) -> float | None:
    from subtitle_plausibility import video_duration_s

    return video_duration_s(video)


def _disputed(sidecars) -> bool:
    """Two sidecars of the video do not agree: an open question a witness can answer."""
    return any(relation(align(a.starts, b.starts)) != AGREE for a, b in combinations(sidecars, 2))


@dataclass
class _Judged:
    verdicts: list[Verdict] = field(default_factory=list)
    unclear: int = 0
    pending: bool = False
    sidecars: list = field(default_factory=list)
    duration_s: float | None = None


def _evidence_for(
    video: str, budget: list[int] | None, twins: dict[str, str] | None = None, sidecars=None
) -> _Judged:
    """The verdicts for one video. ``twins`` maps a sidecar to the other episode holding
    the same dialogue; ``budget`` None leaves the embedded tracks out."""
    if sidecars is None:
        sidecars = tracks.sidecar_tracks(video)
    if not sidecars:
        return _Judged()
    if twins:
        sidecars = [replace(s, twin_of=twins.get(s.path, "")) for s in sidecars]
    embedded, pending = [], False
    if budget is not None:
        try:
            embedded, pending = tracks.embedded_tracks(video, budget)
        except Exception as exc:  # noqa: BLE001 — no probe, no embedded witness
            logger.debug("language-agreement audit: no embedded tracks for %s: %s", video, exc)
    if pending:
        return _Judged(pending=True, sidecars=sidecars)
    duration = _duration(video)
    verdicts, unclear = judge_video(sidecars, embedded, duration)
    return _Judged(verdicts, unclear, False, sidecars, duration)


def _finding(video: str, verdict: Verdict, duration_s: float | None) -> AgreementFinding:
    culprit, reference, alignment = verdict.culprit, verdict.reference, verdict.alignment
    embedded = reference.stream is not None
    try:
        stat = os.stat(culprit.path)
        token = (str(stat.st_mtime_ns), stat.st_size)
    except OSError:
        token = (None, None)
    return AgreementFinding(
        video=video,
        language_a=culprit.language,
        language_b=reference.language,
        sidecar_a=culprit.path,
        sidecar_b=reference.path,
        share=alignment.share,
        baseline=alignment.baseline,
        lift=alignment.lift,
        offset_s=verdict.offset_s,
        lines_a=culprit.lines,
        lines_b=reference.lines,
        source_b=SOURCE_EMBEDDED if embedded else SOURCE_SIDECAR,
        stream_b=reference.stream,
        kind=verdict.kind,
        culprit=culprit.path,
        evidence=verdict.evidence,
        twin_of=culprit.twin_of,
        duration_s=round(duration_s, 1) if duration_s else None,
        culprit_mtime_ns=token[0],
        culprit_size=token[1],
    )


def _findings_of(video: str, judged: _Judged) -> list[AgreementFinding]:
    return [_finding(video, verdict, judged.duration_s) for verdict in judged.verdicts]


def _synopsis_finding(verdict, track) -> AgreementFinding:
    """A finding from the synopsis witness: side B is the other episode's synopsis."""
    from services.agreement_evidence import KIND_CONTENT
    from services.synopsis_witness import EVIDENCE_SYNOPSIS

    try:
        stat = os.stat(verdict.sidecar)
        token = (str(stat.st_mtime_ns), stat.st_size)
    except OSError:
        token = (None, None)
    return AgreementFinding(
        video=verdict.video,
        language_a=track.language,
        language_b=track.language,
        sidecar_a=verdict.sidecar,
        sidecar_b="",
        share=0.0,
        baseline=0.0,
        lift=0.0,
        offset_s=None,
        lines_a=track.lines,
        lines_b=0,
        source_b=SOURCE_SYNOPSIS,
        kind=KIND_CONTENT,
        culprit=verdict.sidecar,
        evidence=(EVIDENCE_SYNOPSIS,),
        culprit_mtime_ns=token[0],
        culprit_size=token[1],
        synopsis={
            "episode": verdict.episode,
            "own": verdict.own,
            "other_episode": verdict.other_episode,
            "other_video": verdict.other_video,
            "other": verdict.other,
        },
    )


def _synopsis_track(sidecars) -> object | None:
    from services.synopsis_witness import SYNOPSIS_LANGUAGE

    return next((s for s in sidecars if s.language == SYNOPSIS_LANGUAGE), None)


def _synopsis_findings(
    listing: dict[str, list[str]], sidecars_of: dict[str, list], named: set[tuple[str, str]]
) -> tuple[list[AgreementFinding], int]:
    """What the synopsis witness names among the sidecars no other evidence named."""
    from services.synopsis_witness import witness_series

    findings, unclear = [], 0
    for key in sorted(listing):
        track_of = {}
        for video in listing[key]:
            track = _synopsis_track(sidecars_of.get(video) or [])
            if track is not None and (video, track.language) not in named:
                track_of[video] = track
        if len(track_of) < 2:
            continue
        try:
            verdicts, left = witness_series(
                key, sorted(track_of), lambda v: track_of[v].path if v in track_of else None
            )
        # One series must not stop the audit.
        except Exception as exc:  # noqa: BLE001
            logger.warning("language-agreement audit: no synopsis witness for %s: %s", key, exc)
            continue
        unclear += left
        findings.extend(_synopsis_finding(v, track_of[v.video]) for v in verdicts)
    return findings, unclear


def _other_episode(video: str, candidates: list[str], series_of: dict[str, str]) -> str:
    """The first of ``candidates`` that is another episode of the video's series."""
    from services.duplicate_dialogue_audit import _numbering

    own = _numbering(video)
    for other in candidates:
        if other == video or series_of.get(other) != series_of.get(video):
            continue
        numbering = _numbering(other)
        if own is not None and numbering is not None and numbering != own:
            return other
    return ""


def _judge_with_twins(
    open_videos: dict[str, _Judged],
    holders: dict[tuple[str, str], list[str]],
    series_of: dict[str, str],
    budget: list[int],
    clean: set[str],
) -> None:
    """Judge the unattributed videos again, knowing which sidecar is another episode's copy.

    A copy only counts when the other episode was judged and agrees with itself: two
    episodes that hold the same file and both disagree with their other language name
    nobody, and a pending, failed or condemned episode is no reference either.
    """
    for video, judged in open_videos.items():
        twins = {}
        for sidecar in judged.sidecars:
            others = [v for v in holders.get((sidecar.language, sidecar.digest), []) if v != video]
            twin = _other_episode(video, [v for v in others if v in clean], series_of)
            if twin:
                twins[sidecar.path] = twin
        if twins:
            again = _evidence_for(video, budget, twins, judged.sidecars)
            if not again.pending:
                open_videos[video] = again


def audit_language_agreement(
    language: str | None = None,
    max_extracts: int = MAX_EMBEDDED_EXTRACTS,
    *,
    text_check: bool = False,
    synopsis_check: bool = True,
    translate=None,
    progress=None,
    should_stop=None,
) -> AgreementScan:
    """The sidecars the evidence names, over every video of the library (not only the wanted ones).

    At most ``max_extracts`` embedded tracks are extracted per call: first for the
    videos whose sidecars disagree, then in library order; the rest is ``pending``.
    ``text_check`` adds the optional translation tiebreaker (see
    ``agreement_text_check``); ``translate`` replaces the configured backend (tests).
    ``synopsis_check`` adds the synopsis witness for the sidecars nothing else named
    (``synopsis_witness``): two Sonarr requests per series.
    ``progress(done, total)`` and ``should_stop()`` are the background job's hooks
    (``services.audit_jobs``): every sidecar of the library is read, which takes
    minutes on a NAS.
    """
    from services.library_videos import library_videos

    tracks.load_cache()
    listing = library_videos()
    series_of = {video: key for key, videos in listing.items() for video in videos}
    videos = sorted(series_of)
    scan = AgreementScan()
    budget = [max_extracts]
    results: dict[str, _Judged] = {}
    holders: dict[tuple[str, str], list[str]] = {}
    later: list[str] = []
    clean: set[str] = set()  # judged and in agreement: the only valid reference twins
    sidecars_of: dict[str, list] = {}

    def judge(video: str, sidecars=None) -> None:
        judged = _evidence_for(video, budget, sidecars=sidecars)
        if judged.pending:
            scan.pending += 1
            return
        scan.videos += 1
        if judged.verdicts or judged.unclear:
            results[video] = judged
        else:
            clean.add(video)
        if tracks.unsaved() >= tracks.SAVE_EVERY:
            tracks.save_cache()  # a restart continues from here

    for done, video in enumerate(videos, 1):
        if should_stop is not None and should_stop():
            scan.cancelled = True
            break
        try:
            sidecars = tracks.sidecar_tracks(video)
            sidecars_of[video] = sidecars
            for sidecar in sidecars:
                holders.setdefault((sidecar.language, sidecar.digest), []).append(video)
            if not sidecars:
                pass
            elif _disputed(sidecars) or tracks.embedded_cached(video):
                judge(video, sidecars)
            else:
                later.append(video)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the audit
            logger.warning("language-agreement audit: skipped %s: %s", video, exc)
        if progress is not None:
            progress(done - len(later), len(videos))
    for left, video in enumerate(later):
        if scan.cancelled or (should_stop is not None and should_stop()):
            scan.cancelled = True
            scan.pending += len(later) - left
            break
        if budget[0] <= 0:
            scan.pending += len(later) - left
            break
        try:
            judge(video)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the audit
            logger.warning("language-agreement audit: skipped %s: %s", video, exc)
        if progress is not None:
            progress(len(videos) - len(later) + left + 1, len(videos))
    tracks.save_cache()

    open_videos = {v: j for v, j in results.items() if j.unclear}
    _judge_with_twins(open_videos, holders, series_of, budget, clean)
    results.update(open_videos)
    for video in sorted(results):
        judged = results[video]
        scan.unclear += judged.unclear
        for finding in _findings_of(video, judged):
            if not language or language in (finding.language_a, finding.language_b):
                scan.findings.append(finding)
    if synopsis_check and not scan.cancelled:
        named = {
            (video, verdict.culprit.language)
            for video, judged in results.items()
            for verdict in judged.verdicts
        }
        found, left = _synopsis_findings(listing, sidecars_of, named)
        scan.unclear += left
        scan.findings.extend(f for f in found if not language or language == f.language_a)
    if text_check:
        from services.agreement_text_check import annotate

        scan.findings = annotate(scan.findings, translate=translate)
    return scan


def scan_language_agreement(
    language: str | None = None, max_extracts: int = MAX_EMBEDDED_EXTRACTS, **kwargs
) -> list[AgreementFinding]:
    """The findings of :func:`audit_language_agreement` alone."""
    return audit_language_agreement(language, max_extracts, **kwargs).findings


#: Embedded tracks a requeue may extract per picked video (normally all cached by the scan).
_REQUEUE_EXTRACTS_PER_VIDEO = 8


def _library_videos_among(videos: set[str]) -> list[str]:
    """Those of ``videos`` the library lists, asked per folder (never the whole library)."""
    from services.library_videos import iter_library_videos

    known: set[str] = set()
    for folder in sorted({os.path.dirname(video) for video in videos}):
        known.update(v.path for v in iter_library_videos(path=folder) if v.path in videos)
    return sorted(known)


def _twin_stands(twin: str, budget: list[int]) -> bool:
    """Whether the reference twin is, right now, judged and in agreement with itself."""
    try:
        judged = _evidence_for(twin, budget)
    except Exception as exc:  # noqa: BLE001 — a twin that cannot be read is no reference
        logger.warning("language-agreement audit: twin %s unreadable: %s", twin, exc)
        return False
    return not (judged.pending or judged.verdicts or judged.unclear)


def _twins_of_last_pass(videos: list[str], budget: list[int]) -> dict[str, dict[str, str]]:
    """``{video: {sidecar: twin video}}`` the last pass named, where the copy still stands.

    The re-check of a requeue reads the picked videos alone and cannot see the other
    episode, so it takes the twin from the last result and reads that one video to
    confirm that it still holds the same dialogue.
    """
    from services import audit_jobs

    last = (audit_jobs.language_agreement.state()["last"] or {}).get("result") or {}
    out: dict[str, dict[str, str]] = {}
    for finding in last.get("findings") or []:
        video, twin = finding.get("video"), finding.get("twin_of")
        if video not in videos or not twin:
            continue
        own = {s.path: s for s in tracks.sidecar_tracks(video)}.get(finding.get("culprit"))
        if (
            own
            and any(
                s.language == own.language and s.digest == own.digest
                for s in tracks.sidecar_tracks(twin)
            )
            and _twin_stands(twin, budget)
        ):
            out.setdefault(video, {})[own.path] = twin
    return out


def _synopsis_of_last_pass(videos: list[str]) -> dict[tuple[str, str], str]:
    """``{(video, language): culprit}`` the last pass named by synopsis, where it still stands.

    The witness compares the episodes of a season with each other, so it cannot judge
    a picked video alone: the series of each picked synopsis finding is read again
    (its sidecars and Sonarr's overviews), once per series. That is one Sonarr series
    lookup and two episode requests per series picked, never a library scan.
    """
    from services import audit_jobs
    from services.library_videos import library_videos
    from services.synopsis_witness import witness_series

    last = (audit_jobs.language_agreement.state()["last"] or {}).get("result") or {}
    picked = {
        finding["video"]: finding.get("culprit")
        for finding in last.get("findings") or []
        if finding.get("video") in videos and finding.get("source_b") == SOURCE_SYNOPSIS
    }
    out: dict[tuple[str, str], str] = {}
    seen: set[str] = set()
    for video in sorted(picked):
        # The folder, not the file: a listing narrowed to a file holds that file alone.
        for key, members in library_videos(path=os.path.dirname(video)).items():
            if video not in members or key in seen:
                continue
            seen.add(key)
            track_of = {}
            for member in members:
                track = _synopsis_track(tracks.sidecar_tracks(member))
                if track is not None:
                    track_of[member] = track
            verdicts, _unclear = witness_series(
                key, sorted(track_of), lambda v: track_of[v].path if v in track_of else None
            )
            for verdict in verdicts:
                if verdict.video in picked and verdict.sidecar == picked[verdict.video]:
                    out[(verdict.video, track_of[verdict.video].language)] = verdict.sidecar
    return out


def _is_the_scanned_file(path: str, exact: dict) -> bool:
    """Whether ``path`` is the file the finding named, unchanged since the scan."""
    if exact.get("path") != path:
        return False
    try:
        stat = os.stat(path)
    except OSError:
        return False
    for key, now in (("mtime_ns", stat.st_mtime_ns), ("size", stat.st_size)):
        if exact.get(key) is not None and str(exact[key]) != str(now):
            return False
    return True


def requeue_findings(
    chosen: list[tuple[str, str]], exact: dict[tuple[str, str], dict] | None = None
) -> int:
    """Trash the culprit sidecar of each picked (video, language) and search again.

    Only sidecars the evidence still names count, so the request cannot name an
    arbitrary file. That is re-checked on the picked videos alone: a full library scan
    inside the request was slow, and its embedded-track budget could drop picks without
    a word. The file goes to the restorable subtitle trash: a sidecar that stays counts
    as the language's subtitle for the scanner, so the search would never be asked for
    another one.

    ``exact`` optionally maps a picked pair to the finding's ``path`` (and ``mtime_ns``,
    ``size``): the pair then only counts when the culprit is still that very file,
    unchanged, so a language never resolves to some other sidecar than the one shown.
    """
    from services.sidecar_trash import trash_batch
    from services.suspect_sidecars import requeue_videos

    videos = _library_videos_among({video for video, _language in chosen})
    budget = [len(videos) * _REQUEUE_EXTRACTS_PER_VIDEO]
    twins = _twins_of_last_pass(videos, budget)
    paths: dict[tuple[str, str], str] = {}
    for video in videos:
        try:
            judged = _evidence_for(video, budget, twins.get(video))
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the others
            logger.warning("language-agreement audit: skipped %s: %s", video, exc)
            continue
        for verdict in judged.verdicts:  # the reference side is never touched
            pair = (video, verdict.culprit.language)
            if (
                exact
                and pair in exact
                and not _is_the_scanned_file(verdict.culprit.path, exact[pair])
            ):
                continue
            paths[pair] = verdict.culprit.path
    try:
        by_synopsis = _synopsis_of_last_pass(videos)
    # The timing verdicts stand without it.
    except Exception as exc:  # noqa: BLE001
        logger.warning("language-agreement audit: synopsis re-check failed: %s", exc)
        by_synopsis = {}
    for pair, path in by_synopsis.items():
        if exact and pair in exact and not _is_the_scanned_file(path, exact[pair]):
            continue
        paths.setdefault(pair, path)
    wanted = sorted({pair for pair in chosen if pair in paths})
    moved = set(
        trash_batch(
            [paths[pair] for pair in wanted],
            log_action="requeued",
            summary_key="language_mismatch_requeued",
        )
    )
    pairs = [pair for pair in wanted if paths[pair] in moved]
    if pairs:
        requeue_videos(pairs)
    logger.info("language-agreement audit: %d of %d chosen requeued", len(pairs), len(chosen))
    return len(pairs)
