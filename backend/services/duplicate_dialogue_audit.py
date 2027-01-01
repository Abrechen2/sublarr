"""Find episodes of one series whose subtitles hold the very same dialogue.

Prod 2026-12: 'Can a Boy-Girl Friendship Survive' S01E01 and S01E02 each had only a
``.de.ass``, both with 416 Dialogue lines at identical times and with identical text;
the file hashes differed only in the header. Two episodes never share their dialogue,
so one of the files belongs to another episode, and no name check can see it.

Every sidecar is fingerprinted by its spoken lines: start time rounded to 0.1 s plus the
text without override tags, case and spacing. End times are left out, and so is
everything that is typesetting (sign, song and type styles, lines positioned with
``\\pos``/``\\move``, lines that are only a symbol): the real case differed in exactly
those ~20 of 416 lines, which an all-lines fingerprint never matched. Sidecars of one
series, language and format across different videos form a group when their line sets
are the same (``exact``, the high-confidence class) or nearly the same (``near``,
Jaccard similarity of at least ``MIN_SIMILARITY``; the group reports its similarity).
Near matches are found through MinHash sketch buckets, never by comparing every pair.

A group cannot say by itself which member is wrong. Each member is ranked by its own
provenance: the release the newest automatic download won with is read for the
episode it names. A member whose release names its own episode is kept; only one whose
release names another episode is flagged. A member of unknown origin is never flagged
on the strength of another member's match: it stays for the user to pick. When the
releases do not decide (no download row, no numbering, or several members that match),
the group is ``undecided``: the latest-written member is suggested. The requeue takes
only the paths the user picks, moves them to the restorable trash and searches the
language again.

A special (season 0) often is a season episode again, so specials are left out of a
group that holds season episodes.

A group without provenance is ranked by the video's own embedded track where it has
one: the member whose lines fall where the embedded track speaks is the likely owner.
That is a hint for the user, never a reason to trash on its own.

Cost: each sidecar is read once and its fingerprint cached by file revision. The
cache is also kept in a file under the config directory, so a restart does not read
the library again. The scan runs as a background job (``services.audit_jobs``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from services.duplicate_dialogue_numbering import SeriesNumbering
from services.library_videos import library_videos

if TYPE_CHECKING:
    from db.models.providers import SubtitleDownload

logger = logging.getLogger(__name__)

#: Fewer dialogue lines than this say too little to tell one episode from another.
MIN_LINES = 20
#: A match of fewer lines may be a section that repeats from episode to episode (OP, ED,
#: recap): it is reported but never has a culprit, a flag or a requeue.
MIN_DECIDABLE_LINES = 60
#: Uncached sidecars read in one pass when the caller sets no cap of its own.
MAX_FILES_PER_SCAN = 4000
#: Remembered fingerprints; the cache is dropped when it grows past this.
_CACHE_LIMIT = 50000
#: Rows loaded per query when the provenance of grouped videos is read.
_LOAD_CHUNK = 500
#: Timing resolution of the fingerprint, in milliseconds.
_TIME_STEP_MS = 100
#: Share of lines two sidecars must have in common (Jaccard) to be the same dialogue.
MIN_SIMILARITY = 0.9
#: MinHash sketch: ``_BANDS`` buckets of ``_ROWS`` values each. Two files that share
#: 90 % of their lines meet in at least one bucket with probability > 0.999, two that
#: share 30 % in under 1 % of the cases.
_BANDS, _ROWS = 12, 6
_SKETCH = _BANDS * _ROWS
_PRIME = (1 << 61) - 1
#: Newly read fingerprints after which the cache file is written during a scan.
_SAVE_EVERY = 500
#: Embedded tracks extracted per scan to rank groups without provenance.
MAX_EMBEDDED_EXTRACTS = 200
#: Sidecars one requeue may name, and the uncached files it may read per named path.
MAX_REQUEUE_PATHS = 200
REQUEUE_FILES_PER_PATH = 250
# Never less than a season or two of sidecars: one pick in a big series must still be judged.
REQUEUE_MIN_FILES = 2000
CACHE_FILE = "duplicate_dialogue_fingerprints.json"

_SIDECAR_FORMATS = frozenset({"ass", "ssa", "srt", "vtt"})
_TAG = re.compile(r"<[^>]+>|\{[^{}]*\}")
_SPACE = re.compile(r"\s+")
#: Styles that carry typesetting, not speech (on top of ``ass_utils.classify_styles``).
_TYPESET_STYLE = re.compile(
    r"type|sign|song|karaoke|kfx|lyric|romaji|(?<!sub)title|credit|staff|caption|note|insert"
    r"|opening|ending|(?:^|[\s_.-])(?:op|ed)\d*(?:$|[\s_.-])",
    re.IGNORECASE,
)
#: Override tags only typesetting uses: positioned, moved, clipped, drawn or karaoke lines.
_TYPESET_TAG = re.compile(r"\\(?:pos|move|org|i?clip)\s*\(|\\p[1-9]|\\k[fo]?\d")


@dataclass(frozen=True)
class Fingerprint:
    digest: str
    lines: int
    #: MinHash values of the line set, for the near-duplicate buckets.
    sketch: tuple[int, ...]
    #: SHA-256 of the entire file. The dialogue digest ignores headers and styling.
    sha256: str


_FileKey = tuple[str, int, int, int, int]
_cache: dict[_FileKey, Fingerprint | None] = {}
#: Line hashes of files read by this process; a cache entry loaded from the file has
#: none and is read again only when it becomes a near-duplicate candidate.
_line_sets: dict[_FileKey, frozenset[int]] = {}
_cache_lock = threading.Lock()
_cache_loaded = False
_unsaved = 0


def clear_cache() -> None:
    """Forget every fingerprint, also the saved ones (tests)."""
    global _cache_loaded, _unsaved
    with _cache_lock:
        _cache.clear()
        _line_sets.clear()
        _cache_loaded = True  # an emptied cache is not refilled from the file
        _unsaved = 0


def _cache_path() -> str | None:
    try:
        from config import get_settings

        folder = getattr(get_settings(), "config_dir", None)
    except Exception as exc:  # noqa: BLE001 — no settings: the cache stays in memory
        logger.debug("duplicate-dialogue audit: no config dir: %s", exc)
        return None
    return os.path.join(folder, "cache", CACHE_FILE) if folder else None


def load_cache() -> int:
    """Read the saved fingerprints (once per process). Returns how many are known."""
    global _cache_loaded
    with _cache_lock:
        if _cache_loaded:
            return len(_cache)
        _cache_loaded = True
    path = _cache_path()
    if not path or not os.path.isfile(path):
        return 0
    try:
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        if saved.get("version") != 2:
            return 0  # Old entries have no content digest for the requeue check.
        entries = {}
        for raw_key, value in saved.get("files", {}).items():
            name, mtime, size, ctime, inode = raw_key.rsplit("|", 4)
            entries[(name, int(mtime), int(size), int(ctime), int(inode))] = (
                Fingerprint(value[0], int(value[1]), tuple(value[2]), value[3]) if value else None
            )
    except (OSError, ValueError, TypeError, IndexError) as exc:
        logger.warning("duplicate-dialogue audit: fingerprint cache unreadable: %s", exc)
        return 0
    with _cache_lock:
        for key, value in entries.items():
            _cache.setdefault(key, value)
        return len(_cache)


def save_cache() -> bool:
    """Write the fingerprints next to the database. False when that is not possible."""
    global _unsaved
    path = _cache_path()
    if not path:
        return False
    with _cache_lock:
        files = {
            "|".join(map(str, key)): (
                [fp.digest, fp.lines, list(fp.sketch), fp.sha256] if fp else None
            )
            for key, fp in _cache.items()
        }
        _unsaved = 0
    try:
        from utils.atomic_write import atomic_write_bytes

        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_bytes(path, json.dumps({"version": 2, "files": files}).encode("utf-8"))
    except OSError as exc:
        logger.warning("duplicate-dialogue audit: cannot save the fingerprint cache: %s", exc)
        return False
    return True


@dataclass(frozen=True)
class DuplicateMember:
    video: str
    sidecar: str
    episode: str
    modified_at: float
    size_bytes: int
    #: "match" (the winning release names this episode), "mismatch" (another one) or "unknown".
    provenance: str
    release: str
    flagged: bool
    #: How well the lines fall where the video's own embedded track speaks (the
    #: language-agreement lift); None when the video has no usable embedded track.
    embedded_lift: float | None = None
    #: The witnesses or a single matching release among mismatches identify this video.
    likely_owner: bool = False
    #: What the cheap witnesses (other-language sidecar, runtime, header, embedded track)
    #: said about this member, as ``{kind, verdict, detail}``; empty when none could tell.
    evidence: tuple[dict, ...] = ()
    sha256: str = ""


@dataclass(frozen=True)
class DuplicateGroup:
    series: str
    language: str
    format: str
    dialogue_lines: int
    undecided: bool
    members: tuple[DuplicateMember, ...]
    #: "exact" (the same spoken lines) or "near" (at least ``MIN_SIMILARITY`` of them).
    match: str = "exact"
    #: The lowest similarity that links a member to the group, 0..1.
    similarity: float = 1.0
    #: The match is too short to tell a copy from a section every episode repeats.
    ambiguous: bool = False
    #: The members' videos are the same file under several episodes (same size): the
    #: subtitles are right, the duplicate is the video. Never flagged, never requeued.
    duplicate_video: bool = False

    def as_dict(self) -> dict:
        return {
            "series": self.series,
            "language": self.language,
            "format": self.format,
            "dialogue_lines": self.dialogue_lines,
            "undecided": self.undecided,
            "match": self.match,
            "similarity": self.similarity,
            "ambiguous": self.ambiguous,
            "duplicate_video": self.duplicate_video,
            "members": [m.__dict__ for m in self.members],
        }


@dataclass
class DuplicateScan:
    groups: list[DuplicateGroup] = field(default_factory=list)
    #: Sidecars read from disk in this pass (the rest came from the cache).
    files_read: int = 0
    #: The pass hit the file cap; running it again continues from the cache.
    capped: bool = False
    #: The pass was stopped before it reached the end of the library.
    cancelled: bool = False

    def as_dict(self) -> dict:
        return {
            "count": len(self.groups),
            "groups": [g.as_dict() for g in self.groups],
            "files_read": self.files_read,
            "capped": self.capped,
            "cancelled": self.cancelled,
        }


def _normalise(text: str) -> str:
    return _SPACE.sub(" ", _TAG.sub("", text)).strip().casefold()


def spoken_lines(content: bytes) -> tuple[list[tuple[int, str]], int, bool] | None:
    """``(spoken lines, visible events, is ASS)``; None when unreadable.

    A spoken line is ``(start ms, normalised text)``. Typesetting is left out: sign,
    song and type styles, positioned or drawn lines, lines that are only a symbol.
    """
    import subtitle_dialogue as sd

    parsed = sd._parse(content)
    if parsed is None:
        return None
    subs, is_ass = parsed
    try:
        dialog_styles = None
        if is_ass:
            from ass_utils import classify_styles

            dialog_styles, _signs = classify_styles(subs)
        lines, visible = [], 0
        for event, plain, is_dialogue in sd._visible_events(subs, dialog_styles):
            visible += 1
            if not is_dialogue:
                continue
            if is_ass and (
                _TYPESET_STYLE.search(event.style or "") or _TYPESET_TAG.search(event.text or "")
            ):
                continue
            text = _normalise(plain)
            if len(text) < 2 or not any(ch.isalnum() for ch in text):
                continue  # a note, a dash: nothing an episode is told apart by
            lines.append((event.start, text))
    except Exception as exc:  # noqa: BLE001 — no fingerprint rather than a failed audit
        logger.debug("duplicate-dialogue audit: lines unreadable: %s", exc)
        return None
    return lines, visible, is_ass


def _line_hashes(content: bytes) -> frozenset[int] | None:
    """One hash per spoken line (start time and text); None when unreadable."""
    found = spoken_lines(content)
    if found is None:
        return None
    keys = {f"{round(start / _TIME_STEP_MS)}|{text}" for start, text in found[0]}
    return frozenset(
        int.from_bytes(hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest(), "big")
        for key in keys
    )


def _coefficients() -> list[tuple[int, int]]:
    import random

    rng = random.Random(0x5B1A22)  # noqa: S311 — fixed, so saved sketches stay comparable
    return [(rng.randrange(1, _PRIME), rng.randrange(_PRIME)) for _ in range(_SKETCH)]


_COEFFICIENTS = _coefficients()


def _sketch(lines: frozenset[int]) -> tuple[int, ...]:
    return tuple(min((a * h + b) % _PRIME for h in lines) & 0xFFFFFFFF for a, b in _COEFFICIENTS)


def _fingerprint_of(lines: frozenset[int] | None, content: bytes) -> Fingerprint | None:
    if not lines or len(lines) < MIN_LINES:
        return None
    packed = b"".join(h.to_bytes(8, "big") for h in sorted(lines))
    digest = hashlib.sha1(packed, usedforsecurity=False).hexdigest()
    return Fingerprint(digest, len(lines), _sketch(lines), hashlib.sha256(content).hexdigest())


def fingerprint(content: bytes) -> tuple[str, int] | None:
    """``(digest, spoken lines)`` of the normalised dialogue, None when too short or unreadable."""
    fp = _fingerprint_of(_line_hashes(content), content)
    return (fp.digest, fp.lines) if fp else None


def _fingerprint_file(path: str) -> tuple[Fingerprint | None, frozenset[int] | None]:
    with open(path, "rb") as fh:
        content = fh.read()
    lines = _line_hashes(content)
    return _fingerprint_of(lines, content), lines


def _jaccard(a: frozenset[int], b: frozenset[int]) -> float:
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def _numbering(video: str):
    from services.wrong_episode_audit import _video_numbering

    return _video_numbering(video)


def _episode_label(video: str) -> str:
    numbering = _numbering(video)
    if numbering is None:
        return ""
    season, episodes = numbering
    return f"S{season:02d}" + "".join(f"E{e:02d}" for e in episodes)


def _sidecars(video: str):
    """``(path, language, format)`` of the plain full sidecars next to ``video``."""
    from config_language_data import normalize_language_code
    from services.sidecar_scan import scan_subtitle_sidecars

    for sidecar in scan_subtitle_sidecars(video):
        fmt = str(sidecar.get("format") or "").lower()
        if sidecar.get("modifier") or sidecar.get("combined") or fmt not in _SIDECAR_FORMATS:
            continue
        if not sidecar.get("language"):
            continue
        yield sidecar["path"], normalize_language_code(sidecar["language"]), fmt


def _cached_fingerprint(path: str, budget: list[int]):
    """``(fingerprint or None, read, cache key)``; ``read`` is False when the cache answered.

    ``budget`` is a one-element list holding the uncached reads still allowed;
    a spent budget returns ``read`` None — the file is left for the next pass.
    """
    global _unsaved
    try:
        stat = os.stat(path)
    except OSError:
        return None, False, None
    key = (path, stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns, stat.st_ino)
    with _cache_lock:
        if key in _cache:
            return _cache[key], False, key
    if budget[0] <= 0:
        return None, None, key
    budget[0] -= 1
    lines = None
    try:
        value, lines = _fingerprint_file(path)
    except OSError as exc:
        logger.debug("duplicate-dialogue audit: cannot read %s: %s", path, exc)
        value = None
    with _cache_lock:
        if len(_cache) >= _CACHE_LIMIT:
            _cache.clear()
            _line_sets.clear()
        _cache[key] = value
        if value is not None and lines is not None:
            _line_sets[key] = lines
        _unsaved += 1
    return value, True, key


def _lines_of(entry: _Entry) -> frozenset[int] | None:
    """The line hashes of an entry: from memory, or read again (a candidate pair only)."""
    with _cache_lock:
        known = _line_sets.get(entry.key)
    if known is not None:
        return known
    try:
        _fp, lines = _fingerprint_file(entry.sidecar)
    except OSError:
        return None
    if lines is not None:
        with _cache_lock:
            _line_sets[entry.key] = lines
    return lines


@dataclass(frozen=True)
class _Entry:
    video: str
    sidecar: str
    modified_at: float
    size_bytes: int
    fingerprint: Fingerprint | None = None
    key: tuple | None = None


def _provenance_rows(
    videos: set[str], languages: set[str]
) -> dict[tuple[str, str], SubtitleDownload]:
    """The newest download for each video and language, including non-provider rows."""
    from sqlalchemy import func

    from db.models.providers import SubtitleDownload
    from extensions import db

    out: dict[tuple[str, str], SubtitleDownload] = {}
    ordered = sorted(videos)
    for start in range(0, len(ordered), _LOAD_CHUNK):
        chunk = ordered[start : start + _LOAD_CHUNK]
        rows = (
            db.session.query(SubtitleDownload)
            .filter(
                SubtitleDownload.file_path.in_(chunk),
                SubtitleDownload.language.in_(languages),
                # A forced or SDH download says nothing about the full track beside it.
                func.coalesce(SubtitleDownload.subtitle_type, "full") == "full",
            )
            .order_by(SubtitleDownload.downloaded_at.desc(), SubtitleDownload.id.desc())
        )
        for row in rows:
            key = (row.file_path, row.language)
            out.setdefault(key, row)
    return out


def _history_names(row: SubtitleDownload | None, sidecar: str) -> tuple[str, ...]:
    """Only let a provider release vote for the sidecar it actually wrote."""
    from services.wrong_episode_audit import (
        _replaced_since_download,
        _rewritten_after,
        _sidecar_for,
        _winner,
    )

    if row is None or (row.source or "provider") != "provider":
        return ()
    filename, release = _winner(row.decision_log_json)
    if (
        not (filename or release)
        or _sidecar_for(row.file_path, row.language, row.format) != sidecar
    ):
        return ()
    if _rewritten_after(row) or _replaced_since_download(row, sidecar):
        return ()
    return release, filename


def _provenance(video: str, names: tuple[str, ...], numbering: SeriesNumbering) -> str:
    """Whether the release names say this video's episode: match, mismatch or unknown."""
    from providers.episode_gate import parse_claims

    video_numbers = _numbering(video)
    names = tuple(n for n in names if n)
    if video_numbers is None or not names:
        return "unknown"
    season, episodes = video_numbers
    claims = [parse_claims(name) for name in names]
    claimed = [(s, eps) for c in claims for s, eps in c.season_episodes]
    if claimed:
        if any(s == season and set(eps) & set(episodes) for s, eps in claimed):
            return "match"
        # A later season may be numbered on from the first: S01E27 or S02E27 for S02E01.
        continued = {n for s, eps in claimed if s in (1, season) for n in eps}
        own_only = not any(s == 1 for s, _eps in claimed)
        if numbering.may_be_absolute(season, episodes, continued, own_season=own_only):
            return "unknown"
        return "mismatch"
    if any(_bare_names_episode(c, season, episodes, numbering) for c in claims if c.bare):
        return "match"
    return "unknown"


def _names_own_episode(member: DuplicateMember) -> bool:
    """Whether the release says so with season and episode; a bare number is too weak."""
    from providers.episode_gate import parse_claims

    return member.provenance == "match" and bool(parse_claims(member.release).season_episodes)


def _bare_names_episode(claims, season: int, episodes: list[int], numbering) -> bool:
    """Whether a number without ``SxxEyy`` is this video's episode.

    "Show S2 - 05" is not S01E05, and "Show - 05" is not S02E05 once Sonarr says that one
    is the 17th episode overall.
    """
    if claims.seasons and season not in claims.seasons:
        return False
    for episode in episodes:
        absolute = numbering.absolute(season, episode) if season > 1 else None
        own = absolute is None or claims.seasons or claims.vague_season
        if (own and episode in claims.bare) or absolute in claims.bare:
            return True
    return False


def _rank(members: list[DuplicateMember]) -> tuple[list[DuplicateMember], bool]:
    """The members with their ``flagged`` set, and whether the group stays undecided."""
    wrong = [m for m in members if m.provenance == "mismatch"]
    if wrong:
        # Only a release that names another episode is evidence against a file. One
        # member's match says nothing about a member of unknown origin.
        flagged = {m.sidecar for m in wrong}
        undecided = False
    else:
        # Several members claim the same dialogue, or nothing speaks against any: the
        # file written last is the likelier copy of an earlier episode's, but the user
        # picks. A member whose release names its own episode is never the suggestion.
        first = min(members, key=lambda m: (m.provenance != "match", m.modified_at, m.sidecar))
        flagged = {m.sidecar for m in members if m is not first and m.provenance != "match"}
        undecided = True
    ranked = [DuplicateMember(**{**m.__dict__, "flagged": m.sidecar in flagged}) for m in members]
    return ranked, undecided


def _file_identity(path: str):
    """What makes two paths one file: device and inode, else the resolved path."""
    try:
        st = os.stat(path)
        return st.st_dev, st.st_ino
    except OSError:
        return os.path.realpath(path)


def _numbers_overlap(a: tuple[int, list[int]] | None, b: tuple[int, list[int]] | None) -> bool:
    return bool(a and b and a[0] == b[0] and set(a[1]) & set(b[1]))


def _distinct_episodes(entries: list[_Entry]) -> list[_Entry]:
    """One entry per episode; specials are dropped when season episodes are present.

    Entries are one episode when their videos are the same file (symlink, hardlink) or
    when their episode numbers overlap in one season (``S01E01-E02`` and ``S01E01``).
    """
    parent = list(range(len(entries)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    numbering = [_numbering(e.video) for e in entries]
    identity = [_file_identity(e.video) for e in entries]
    for i in range(len(entries)):
        for j in range(i):
            if identity[i] == identity[j] or _numbers_overlap(numbering[i], numbering[j]):
                parent[find(i)] = find(j)
    first: dict[int, int] = {}
    for index in range(len(entries)):
        first.setdefault(find(index), index)
    kept = [entries[i] for i in first.values()]
    season_of = {id(entries[i]): numbering[i][0] if numbering[i] else None for i in first.values()}
    regular = [e for e in kept if season_of[id(e)] != 0]
    if regular and len(regular) != len(kept):
        kept = regular
    return sorted(kept, key=lambda e: e.video)


def _clusters(entries: list[_Entry]) -> list[tuple[list[_Entry], float]]:
    """Entries with the same or nearly the same spoken lines: ``(members, similarity)``.

    The same digest links at once. Near duplicates are looked for among the files that
    share a sketch bucket only, each against the first of its bucket, so the cost
    follows the number of files, not the number of pairs.
    """
    parent = list(range(len(entries)))
    lowest: dict[int, float] = {}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int, similarity: float) -> None:
        ri, rj = find(i), find(j)
        low = min(lowest.get(ri, 1.0), lowest.get(rj, 1.0), similarity)
        if ri != rj:
            parent[rj] = ri
        lowest[ri] = low

    by_digest: dict[str, int] = {}
    for index, entry in enumerate(entries):
        first = by_digest.setdefault(entry.fingerprint.digest, index)
        if first != index:
            union(first, index, 1.0)
    buckets: dict[tuple, list[int]] = {}
    for index in by_digest.values():
        sketch = entries[index].fingerprint.sketch
        for band in range(_BANDS):
            key = (band, sketch[band * _ROWS : (band + 1) * _ROWS])
            buckets.setdefault(key, []).append(index)
    checked: set[tuple[int, int]] = set()
    for members in buckets.values():
        first = members[0]
        for other in members[1:]:
            if (first, other) in checked or find(first) == find(other):
                continue
            checked.add((first, other))
            sizes = sorted((entries[first].fingerprint.lines, entries[other].fingerprint.lines))
            if sizes[0] < MIN_SIMILARITY * sizes[1]:
                continue  # the sizes alone rule it out
            a, b = _lines_of(entries[first]), _lines_of(entries[other])
            if a is None or b is None:
                continue
            similarity = _jaccard(a, b)
            if similarity >= MIN_SIMILARITY:
                union(first, other, similarity)
    grouped: dict[int, list[_Entry]] = {}
    for index, entry in enumerate(entries):
        grouped.setdefault(find(index), []).append(entry)
    return [
        (members, lowest.get(root, 1.0)) for root, members in grouped.items() if len(members) > 1
    ]


def _embedded_lift(member: DuplicateMember, budget: list[int]) -> float | None:
    """The best language-agreement lift of the sidecar against the video's embedded tracks."""
    from services import language_agreement_audit as agree

    starts = agree._starts(member.sidecar)
    if not starts or len(starts) < agree.MIN_LINES:
        return None
    try:
        embedded = agree._embedded_by_language(member.video, set(), budget)
    except Exception as exc:  # noqa: BLE001 — no probe, no hint
        logger.debug("duplicate-dialogue audit: no embedded track for %s: %s", member.video, exc)
        return None
    lifts = [agree.agreement(starts, track) for _index, track in embedded.values()]
    return round(max(lifts), 3) if lifts else None


def _rank_by_embedded(members: list[DuplicateMember], budget: list[int]) -> list[DuplicateMember]:
    """For a group the releases do not decide: which member fits its own video.

    A member whose lines fall where its video's embedded track speaks is the likely
    owner; one whose video speaks elsewhere is the suggestion. Only a hint: the group
    stays undecided and nothing is pre-selected or trashed on it.
    """
    from services.language_agreement_audit import MIN_LIFT

    lifts = {m.sidecar: _embedded_lift(m, budget) for m in members}
    owners = {s for s, lift in lifts.items() if lift is not None and lift >= MIN_LIFT}
    strangers = {s for s, lift in lifts.items() if lift is not None and lift < MIN_LIFT}
    decided = bool(owners and strangers)
    return [
        DuplicateMember(
            **{
                **m.__dict__,
                "embedded_lift": lifts[m.sidecar],
                "likely_owner": decided and m.sidecar in owners,
                "flagged": m.sidecar in strangers if decided else m.flagged,
            }
        )
        for m in members
    ]


#: Smaller files are not taken for a video file when comparing sizes.
MIN_VIDEO_BYTES = 1_000_000


def _same_video(entries: list[_Entry]) -> bool:
    """Do all members' videos have exactly the same size (and length, where known)?"""
    sizes = set()
    for entry in entries:
        try:
            sizes.add(os.stat(entry.video).st_size)
        except OSError:
            return False
    if len(sizes) != 1 or min(sizes) < MIN_VIDEO_BYTES:
        return False
    from subtitle_plausibility import video_duration_s

    lengths = {video_duration_s(entry.video) for entry in entries}
    lengths.discard(None)
    return len(lengths) <= 1


def _witnesses(member: DuplicateMember, language: str, numbering: SeriesNumbering):
    """The cheap witnesses' answers for one member (see ``duplicate_dialogue_evidence``)."""
    from services import duplicate_dialogue_evidence as ev
    from services import language_agreement_audit as agree
    from subtitle_plausibility import video_duration_s

    found = []
    starts = agree._starts(member.sidecar)
    siblings = [
        other
        for path, lang, _fmt in _sidecars(member.video)
        if lang != language and (other := agree._starts(path))
    ]
    for item in (
        ev.sibling_evidence(starts, siblings),
        ev.runtime_evidence(starts, video_duration_s(member.video)),
        ev.header_evidence(
            member.sidecar, lambda names: _provenance(member.video, names, numbering)
        ),
    ):
        if item is not None:
            found.append(item)
    if member.provenance in ("match", "mismatch"):
        verdict = ev.FITS if member.provenance == "match" else ev.FOREIGN
        found.append(ev.Evidence("history", verdict, member.release[:80]))
    if member.embedded_lift is not None:
        verdict = ev.FITS if member.embedded_lift >= agree.MIN_LIFT else ev.FOREIGN
        found.append(ev.Evidence("embedded", verdict, f"lift {member.embedded_lift}"))
    return found


def _rank_by_witnesses(
    members: list[DuplicateMember],
    language: str,
    numbering: SeriesNumbering,
    decided_before: bool = False,
) -> tuple[list[DuplicateMember], bool]:
    """Let every witness vote; the group is decided when they separate owner from strangers.

    Identical dialogue belongs to at most one of the episodes. The group is decided
    when the witnesses score one member for its video and another against it. When
    every member scores negative, none of the videos owns the dialogue: all are flagged
    but the group stays undecided, so the requeue still refuses to trash every member.
    Only a suggestion: the requeue takes the paths the user picks.
    """
    from services import duplicate_dialogue_evidence as ev

    votes = {m.sidecar: _witnesses(m, language, numbering) for m in members}
    if decided_before:  # the download history already decided: only record the witnesses
        return [
            DuplicateMember(
                **{**m.__dict__, "evidence": tuple(e.as_dict() for e in votes[m.sidecar])}
            )
            for m in members
        ], False
    scores = {sidecar: ev.score(found) for sidecar, found in votes.items()}
    owners = {s for s, value in scores.items() if value > 0}
    strangers = {s for s, value in scores.items() if value < 0}
    decided = bool(owners and strangers)
    flag = decided or len(strangers) == len(members)
    ranked = [
        DuplicateMember(
            **{
                **m.__dict__,
                "evidence": tuple(e.as_dict() for e in votes[m.sidecar]),
                "likely_owner": decided and m.sidecar in owners,
                "flagged": m.sidecar in strangers if flag else m.flagged,
            }
        )
        for m in members
    ]
    return ranked, not decided


def _owner_elsewhere(raw, series: str, language: str, fmt: str, entries: list[_Entry]) -> str:
    """The label of the episode whose sidecar in another format owns the group's text, or ""."""
    from services.duplicate_dialogue_owner import foreign_owner

    taken = {e.video for e in entries}
    others = [
        (e, e.sidecar, e.key)
        for (other_series, other_language, other_fmt), found in raw.items()
        if other_series == series and other_language == language and other_fmt != fmt
        for e in found
        if e.video not in taken
    ]
    sample = entries[0]
    owner = foreign_owner(sample.sidecar, sample.key, others)
    if owner is None:
        return ""
    # A second file of a member's own episode owns the text rightly: then the member does too.
    number, identity = _numbering(owner.video), _file_identity(owner.video)
    if any(
        _numbers_overlap(number, _numbering(e.video)) or identity == _file_identity(e.video)
        for e in entries
    ):
        return ""
    return f"{_episode_label(owner.video)} {os.path.basename(owner.sidecar)}".strip()


def _build_groups(
    raw: dict[tuple[str, str, str], list[_Entry]], embedded_budget: list[int] | None = None
) -> list[DuplicateGroup]:
    from services.sidecar_trash import derive_series_name

    candidates = []
    for (series, language, fmt), entries in raw.items():
        for members, similarity in _clusters(entries):
            distinct = _distinct_episodes(members)
            if len(distinct) >= 2:
                candidates.append((language, fmt, distinct, similarity, series))
    if not candidates:
        return []
    languages = {c[0] for c in candidates}
    videos = {e.video for c in candidates for e in c[2]}
    downloads = _provenance_rows(videos, languages)
    groups = []
    by_series: dict[str, SeriesNumbering] = {}
    for language, fmt, entries, similarity, series in candidates:
        numbering = by_series.setdefault(series, SeriesNumbering(series))
        members = []
        for entry in entries:
            names = _history_names(downloads.get((entry.video, language)), entry.sidecar)
            members.append(
                DuplicateMember(
                    video=entry.video,
                    sidecar=entry.sidecar,
                    episode=_episode_label(entry.video),
                    modified_at=entry.modified_at,
                    size_bytes=entry.size_bytes,
                    sha256=entry.fingerprint.sha256,
                    provenance=_provenance(entry.video, names, numbering),
                    release=next(filter(None, names), ""),
                    flagged=False,
                )
            )
        ranked, undecided = _rank(members)
        ambiguous = min(e.fingerprint.lines for e in entries) < MIN_DECIDABLE_LINES
        same_video = _same_video(entries)
        if ambiguous or same_video:
            ranked = [DuplicateMember(**{**m.__dict__, "flagged": False}) for m in ranked]
            undecided = True
        elif (
            undecided
            # A release that names its own episode outweighs a copy found elsewhere.
            and not any(_names_own_episode(m) for m in ranked)
            and (owner := _owner_elsewhere(raw, series, language, fmt, entries))
        ):
            ranked = [
                DuplicateMember(
                    **{
                        **m.__dict__,
                        "flagged": True,
                        "evidence": (
                            {"kind": "owner_elsewhere", "verdict": "foreign", "detail": owner},
                        ),
                    }
                )
                for m in ranked
            ]
            undecided = False
        elif embedded_budget is not None:
            if undecided:
                ranked = _rank_by_embedded(ranked, embedded_budget)
            else:  # already decided by the history: still a witness for the quorum
                ranked = [
                    DuplicateMember(
                        **{**m.__dict__, "embedded_lift": _embedded_lift(m, embedded_budget)}
                    )
                    for m in ranked
                ]
            ranked, undecided = _rank_by_witnesses(
                ranked, language, numbering, decided_before=not undecided
            )
        # A single matching release is a useful owner hint only when every other
        # member contradicts its video. Never turn this hint into an extra vote.
        if not undecided and sum(m.flagged for m in ranked) == len(ranked) - 1:
            ranked = [
                replace(m, likely_owner=True)
                if not m.flagged
                and m.provenance == "match"
                and not any(e["verdict"] == "foreign" for e in m.evidence)
                else m
                for m in ranked
            ]
        exact = len({e.fingerprint.digest for e in entries}) == 1
        groups.append(
            DuplicateGroup(
                series=derive_series_name(entries[0].sidecar),
                language=language,
                format=fmt,
                dialogue_lines=min(e.fingerprint.lines for e in entries),
                undecided=undecided,
                members=tuple(ranked),
                match="exact" if exact else "near",
                similarity=1.0 if exact else round(similarity, 3),
                ambiguous=ambiguous,
                duplicate_video=same_video,
            )
        )
    groups.sort(key=lambda g: (g.series, g.language, g.format, g.members[0].video))
    return groups


def _scan(
    listing: dict[str, list[str]],
    language: str | None,
    max_files: int,
    *,
    rank_embedded: bool = False,
    progress=None,
    should_stop=None,
) -> DuplicateScan:
    """The groups among the videos of ``listing`` (``{series key: videos}``).

    ``progress(done videos, total videos, files read)`` and ``should_stop()`` are the
    background job's hooks; a stopped pass reports the groups found so far.
    """
    load_cache()
    result = DuplicateScan()
    budget = [max_files]
    raw: dict[tuple[str, str, str], list[_Entry]] = {}
    total = sum(len(videos) for videos in listing.values())
    done = 0
    for series_key, videos in listing.items():
        if result.cancelled:
            break
        for video in videos:
            if should_stop is not None and should_stop():
                result.cancelled = True
                break
            done += 1
            try:
                sidecars = list(_sidecars(video))
            except Exception as exc:  # noqa: BLE001 — one odd folder must not stop the audit
                logger.warning("duplicate-dialogue audit: skipped %s: %s", video, exc)
                continue
            for path, lang, fmt in sidecars:
                if language and lang != language:
                    continue
                value, read, key = _cached_fingerprint(path, budget)
                if read is None:
                    result.capped = True
                    continue
                result.files_read += bool(read)
                if value is None:
                    continue
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                entry = _Entry(video, path, stat.st_mtime, stat.st_size, value, key)
                raw.setdefault((series_key, lang, fmt), []).append(entry)
            if _unsaved >= _SAVE_EVERY:
                save_cache()  # a restart continues from here
            if progress is not None:
                progress(done, total, result.files_read)
    if _unsaved:
        save_cache()
    embedded_budget = [MAX_EMBEDDED_EXTRACTS] if rank_embedded else None
    result.groups = _build_groups(raw, embedded_budget)
    return result


def scan_duplicate_dialogue(
    language: str | None = None,
    instance: str | None = None,
    max_files: int = MAX_FILES_PER_SCAN,
    *,
    rank_embedded: bool = False,
    progress=None,
    should_stop=None,
) -> DuplicateScan:
    """Groups of different episodes whose sidecars hold the same dialogue.

    ``instance`` restricts the pass to one Sonarr instance; without it every series is
    covered, each instance's series on its own. ``rank_embedded`` adds the embedded
    track hint to groups without provenance (ffmpeg, capped per pass).
    """
    return _scan(
        library_videos(instance),
        language,
        max_files,
        rank_embedded=rank_embedded,
        progress=progress,
        should_stop=should_stop,
    )


def _series_of(sidecars: set[str]) -> dict[str, list[str]]:
    """The library listing of the series the given sidecars belong to, and no other."""
    from services.library_videos import library_videos as scoped_videos

    listing: dict[str, list[str]] = {}
    for folder in sorted({os.path.dirname(path) for path in sidecars}):
        for key, videos in scoped_videos(path=folder).items():
            listing[key] = sorted(set(listing.get(key, [])) | set(videos))
    return listing


def _requeue(
    chosen: list[DuplicateMember], language_of: dict[str, str], *, should_stop=None
) -> int:
    from services.sidecar_trash import trash_batch
    from services.suspect_sidecars import requeue_videos

    moved = set(
        trash_batch(
            [m.sidecar for m in chosen],
            log_action="requeued",
            summary_key="duplicate_dialogue_requeued",
            expected_sha256={m.sidecar: m.sha256 for m in chosen},
            should_stop=should_stop,
        )
    )
    pairs = sorted({(m.video, language_of[m.sidecar]) for m in chosen if m.sidecar in moved})
    if pairs:
        requeue_videos(pairs)
    logger.info("duplicate-dialogue audit: %d of %d chosen requeued", len(pairs), len(chosen))
    return len(pairs)


def requeue_paths(
    paths: list[str],
    *,
    min_witnesses: int | None = None,
    should_stop=None,
    expected_sha256: dict[str, str] | None = None,
) -> int:
    """Trash the picked sidecars (restorable) and search their languages again.

    Only sidecars the audit still reports in a group count, so the request cannot name
    an arbitrary file. That is re-checked on the series of the picked files alone, and
    without the scan's file cap: a full library pass inside the request was slow, and
    with a cold cache (after a restart) it stopped at the cap and dropped picks without
    a word. At least one member of an undecided group always stays: the group cannot
    say which of them is the real one; the same holds for a decided group when every
    member is picked. Groups of duplicate videos are refused here, not only in the UI.
    """
    from services.suspect_sidecars import _file_digest

    picked = set(paths)
    if not picked:
        return 0
    if len(picked) > MAX_REQUEUE_PATHS:
        raise ValueError(f"at most {MAX_REQUEUE_PATHS} paths per requeue")
    chosen: list[DuplicateMember] = []
    language_of: dict[str, str] = {}
    fresh = _scan(
        _series_of(picked),
        None,
        max(REQUEUE_MIN_FILES, len(picked) * REQUEUE_FILES_PER_PATH),
        rank_embedded=min_witnesses is not None,
        should_stop=should_stop,
    )
    if fresh.cancelled or (should_stop is not None and should_stop()):
        return 0
    if min_witnesses is not None:
        # Automation needs a quorum on both scans. Never substitute a newly
        # flagged path for a file that lost its quorum during the recheck.
        if fresh.capped:
            return 0
        picked.intersection_update(acting_paths(fresh.groups, min_witnesses))
        if not picked:
            return 0
    for group in fresh.groups:
        if group.ambiguous or group.duplicate_video:
            continue  # a repeated section or a doubled video proves no wrong subtitle
        take = [m for m in group.members if m.sidecar in picked]
        # A cached copy can go stale on coarse filesystems, even with ctime.
        # Check both the chosen files and the copies that justify removing them.
        if not take or any(
            _file_digest(m.sidecar) != m.sha256
            or (expected_sha256 is not None and expected_sha256.get(m.sidecar) != m.sha256)
            for m in group.members
        ):
            continue
        if len(take) == len(group.members):
            # Every copy picked: no owner is left, so one stays whatever the ranking says.
            keep = min(take, key=lambda m: (m.flagged, m.modified_at, m.sidecar))
            take = [m for m in take if m is not keep]
        chosen.extend(take)
        language_of.update({m.sidecar: group.language for m in group.members})
    if len(chosen) < len(picked):
        logger.info(
            "duplicate-dialogue audit: %d of %d picked files are no longer in a group",
            len(picked) - len(chosen),
            len(picked),
        )
    if should_stop is not None and should_stop():
        return 0
    return _requeue(chosen, language_of, should_stop=should_stop)


#: Files one automatic pass may move; the next weekly pass continues.
MAX_AUTO_REQUEUE = 50


def acting_paths(groups: list[DuplicateGroup], min_witnesses: int) -> list[str]:
    """Sidecars enough witnesses call foreign, in groups that have a decided owner.

    A file qualifies when at least ``min_witnesses`` witnesses say it is foreign and
    none says it fits. Groups of duplicate videos, repeated sections and undecided
    groups never qualify, and neither does a group in which every member would: that
    leaves no owner, and the witnesses cannot name the right episode for any of them.
    """
    paths = []
    for group in groups:
        if group.ambiguous or group.undecided or group.duplicate_video:
            continue
        qualifying = []
        for member in group.members:
            verdicts = [e["verdict"] for e in member.evidence]
            if (
                member.flagged
                and verdicts.count("foreign") >= min_witnesses
                and "fits" not in verdicts
            ):
                qualifying.append(member.sidecar)
        if len(qualifying) < len(group.members):
            paths.extend(qualifying)
    return paths


def auto_requeue(
    scan: DuplicateScan, min_witnesses: int, limit: int = MAX_AUTO_REQUEUE, should_stop=None
) -> dict:
    """Move the qualifying files to the restorable trash and search their languages again.

    A stop request right before the move wins: nothing is moved then.
    """
    paths = acting_paths(scan.groups, min_witnesses)
    picked = paths[:limit]

    def stopped() -> bool:
        if should_stop is not None and should_stop():
            scan.cancelled = True
        return scan.cancelled

    moved = 0
    if picked and not stopped():
        expected = {m.sidecar: m.sha256 for group in scan.groups for m in group.members}
        moved = requeue_paths(
            picked, min_witnesses=min_witnesses, should_stop=stopped, expected_sha256=expected
        )
    return {
        "candidates": len(paths),
        "requeued": moved,
        "min_witnesses": min_witnesses,
    }
