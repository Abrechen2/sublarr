"""Find episodes of one series whose subtitles hold the very same dialogue.

Prod 2026-12: 'Can a Boy-Girl Friendship Survive' S01E01 and S01E02 each had only a
``.de.ass``, both with 416 Dialogue lines at identical times and with identical text;
the file hashes differed only in the header. Two episodes never share their dialogue,
so one of the files belongs to another episode, and no name check can see it.

Every sidecar is fingerprinted by its normalised dialogue: the text without override
tags, case and spacing, with start and end rounded to 0.1 s, in order. Identical
fingerprints of one series, language and format across different videos form a group.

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

Cost: each sidecar is read once and its fingerprint cached by (path, mtime, size);
one pass reads at most ``MAX_FILES_PER_SCAN`` uncached files and reports when it
stopped early, so the next pass continues from the cache.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
from dataclasses import dataclass, field

from services.library_videos import library_videos

logger = logging.getLogger(__name__)

#: Fewer dialogue lines than this say too little to tell one episode from another.
MIN_LINES = 20
#: Uncached sidecars read in one pass; the cache makes the next pass cheap.
MAX_FILES_PER_SCAN = 4000
#: Remembered fingerprints; the cache is dropped when it grows past this.
_CACHE_LIMIT = 50000
#: Rows loaded per query when the provenance of grouped videos is read.
_LOAD_CHUNK = 500
#: Timing resolution of the fingerprint, in milliseconds.
_TIME_STEP_MS = 100

_SIDECAR_FORMATS = frozenset({"ass", "ssa", "srt", "vtt"})
_TAG = re.compile(r"<[^>]+>|\{[^{}]*\}")
_SPACE = re.compile(r"\s+")

_cache: dict[tuple[str, int, int], tuple[str, int] | None] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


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


@dataclass(frozen=True)
class DuplicateGroup:
    series: str
    language: str
    format: str
    dialogue_lines: int
    undecided: bool
    members: tuple[DuplicateMember, ...]

    def as_dict(self) -> dict:
        return {
            "series": self.series,
            "language": self.language,
            "format": self.format,
            "dialogue_lines": self.dialogue_lines,
            "undecided": self.undecided,
            "members": [m.__dict__ for m in self.members],
        }


@dataclass
class DuplicateScan:
    groups: list[DuplicateGroup] = field(default_factory=list)
    #: Sidecars read from disk in this pass (the rest came from the cache).
    files_read: int = 0
    #: The pass hit the file cap; running it again continues from the cache.
    capped: bool = False


def _normalise(text: str) -> str:
    return _SPACE.sub(" ", _TAG.sub("", text)).strip().casefold()


def fingerprint(content: bytes) -> tuple[str, int] | None:
    """``(digest, dialogue lines)`` of the normalised dialogue, None when too short or unreadable."""
    from subtitle_dialogue import dialogue_events

    events = dialogue_events(content)
    if not events or len(events) < MIN_LINES:
        return None
    lines = []
    for start, end, text in events:
        lines.append(
            f"{round(start / _TIME_STEP_MS)}|{round(end / _TIME_STEP_MS)}|{_normalise(text)}"
        )
    digest = hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()  # noqa: S324 — not security
    return digest, len(events)


def _fingerprint_file(path: str) -> tuple[str, int] | None:
    with open(path, "rb") as fh:
        return fingerprint(fh.read())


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
    """``(fingerprint or None, read)``; ``read`` is False when the cache answered.

    ``budget`` is a one-element list holding the uncached reads still allowed;
    a spent budget returns ``(None, None)`` — the file is left for the next pass.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return None, False
    key = (path, stat.st_mtime_ns, stat.st_size)
    with _cache_lock:
        if key in _cache:
            return _cache[key], False
    if budget[0] <= 0:
        return None, None
    budget[0] -= 1
    try:
        value = _fingerprint_file(path)
    except OSError as exc:
        logger.debug("duplicate-dialogue audit: cannot read %s: %s", path, exc)
        value = None
    with _cache_lock:
        if len(_cache) >= _CACHE_LIMIT:
            _cache.clear()
        _cache[key] = value
    return value, True


@dataclass(frozen=True)
class _Entry:
    video: str
    sidecar: str
    modified_at: float
    size_bytes: int


def _provenance_rows(
    videos: set[str], languages: set[str]
) -> dict[tuple[str, str], tuple[str, str, str]]:
    """``{(video, language): (source, release, filename)}`` from the newest download of each."""
    from db.models.providers import SubtitleDownload
    from extensions import db
    from services.wrong_episode_audit import _winner

    out: dict[tuple[str, str], tuple[str, str, str]] = {}
    ordered = sorted(videos)
    for start in range(0, len(ordered), _LOAD_CHUNK):
        chunk = ordered[start : start + _LOAD_CHUNK]
        rows = (
            db.session.query(SubtitleDownload)
            .filter(SubtitleDownload.file_path.in_(chunk), SubtitleDownload.language.in_(languages))
            .order_by(SubtitleDownload.downloaded_at.desc(), SubtitleDownload.id.desc())
        )
        for row in rows:
            key = (row.file_path, row.language)
            if key in out:
                continue
            filename, release = _winner(row.decision_log_json)
            source = row.source or "provider"
            out[key] = (source, release, filename)
    return out


def _provenance(video: str, names: tuple[str, ...]) -> str:
    """Whether the release names say this video's episode: match, mismatch or unknown."""
    from providers.episode_gate import parse_claims
    from services.wrong_episode_audit import _may_be_absolute

    numbering = _numbering(video)
    names = tuple(n for n in names if n)
    if numbering is None or not names:
        return "unknown"
    season, episodes = numbering
    claims = [parse_claims(name) for name in names]
    claimed = [(s, eps) for c in claims for s, eps in c.season_episodes]
    if claimed:
        if any(s == season and set(eps) & set(episodes) for s, eps in claimed):
            return "match"
        if _may_be_absolute(season, episodes[0], *names):
            return "unknown"
        return "mismatch"
    if any(set(c.bare) & set(episodes) for c in claims):
        return "match"
    return "unknown"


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


def _distinct_episodes(entries: list[_Entry]) -> list[_Entry]:
    """One entry per episode; specials are dropped when season episodes are present."""
    by_episode: dict = {}
    for entry in entries:
        numbering = _numbering(entry.video)
        episode = (numbering[0], tuple(numbering[1])) if numbering else entry.video
        by_episode.setdefault(episode, entry)
    regular = {k: v for k, v in by_episode.items() if not (isinstance(k, tuple) and k[0] == 0)}
    if regular and len(regular) != len(by_episode):
        by_episode = regular
    return sorted(by_episode.values(), key=lambda e: e.video)


def _build_groups(
    raw: dict[tuple[str, str, str, str], tuple[int, list[_Entry]]],
) -> list[DuplicateGroup]:
    from services.sidecar_trash import derive_series_name

    candidates = {}
    for key, (lines, entries) in raw.items():
        distinct = _distinct_episodes(entries)
        if len(distinct) >= 2:
            candidates[key] = (lines, distinct)
    if not candidates:
        return []
    languages = {key[1] for key in candidates}
    videos = {e.video for _, entries in candidates.values() for e in entries}
    downloads = _provenance_rows(videos, languages)
    groups = []
    for (_series, language, fmt, _digest), (lines, entries) in candidates.items():
        members = []
        for entry in entries:
            source, release, filename = downloads.get((entry.video, language), ("", "", ""))
            names = (release, filename) if (source or "provider") == "provider" else ()
            members.append(
                DuplicateMember(
                    video=entry.video,
                    sidecar=entry.sidecar,
                    episode=_episode_label(entry.video),
                    modified_at=entry.modified_at,
                    size_bytes=entry.size_bytes,
                    provenance=_provenance(entry.video, names),
                    release=release or filename,
                    flagged=False,
                )
            )
        ranked, undecided = _rank(members)
        groups.append(
            DuplicateGroup(
                series=derive_series_name(entries[0].sidecar),
                language=language,
                format=fmt,
                dialogue_lines=lines,
                undecided=undecided,
                members=tuple(ranked),
            )
        )
    groups.sort(key=lambda g: (g.series, g.language, g.format, g.members[0].video))
    return groups


def _scan(listing: dict[str, list[str]], language: str | None, max_files: int) -> DuplicateScan:
    """The groups among the videos of ``listing`` (``{series key: videos}``)."""
    result = DuplicateScan()
    budget = [max_files]
    raw: dict[tuple[str, str, str, str], tuple[int, list[_Entry]]] = {}
    for series_key, videos in listing.items():
        for video in videos:
            try:
                sidecars = list(_sidecars(video))
            except Exception as exc:  # noqa: BLE001 — one odd folder must not stop the audit
                logger.warning("duplicate-dialogue audit: skipped %s: %s", video, exc)
                continue
            for path, lang, fmt in sidecars:
                if language and lang != language:
                    continue
                value, read = _cached_fingerprint(path, budget)
                if read is None:
                    result.capped = True
                    continue
                result.files_read += bool(read)
                if value is None:
                    continue
                digest, lines = value
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                entry = _Entry(video, path, stat.st_mtime, stat.st_size)
                raw.setdefault((series_key, lang, fmt, digest), (lines, []))[1].append(entry)
    result.groups = _build_groups(raw)
    return result


def scan_duplicate_dialogue(
    language: str | None = None,
    instance: str | None = None,
    max_files: int = MAX_FILES_PER_SCAN,
) -> DuplicateScan:
    """Groups of different episodes whose sidecars hold the same dialogue.

    ``instance`` restricts the pass to one Sonarr instance; without it every series is
    covered, each instance's series on its own.
    """
    return _scan(library_videos(instance), language, max_files)


def _series_of(sidecars: set[str]) -> dict[str, list[str]]:
    """The library listing of the series the given sidecars belong to, and no other."""
    from services.library_videos import library_videos as scoped_videos

    listing: dict[str, list[str]] = {}
    for folder in sorted({os.path.dirname(path) for path in sidecars}):
        for key, videos in scoped_videos(path=folder).items():
            listing[key] = sorted(set(listing.get(key, [])) | set(videos))
    return listing


def _requeue(chosen: list[DuplicateMember], language_of: dict[str, str]) -> int:
    from services.sidecar_trash import trash_batch
    from services.suspect_sidecars import requeue_videos

    moved = set(trash_batch([m.sidecar for m in chosen]))
    pairs = sorted({(m.video, language_of[m.sidecar]) for m in chosen if m.sidecar in moved})
    if pairs:
        requeue_videos(pairs)
    logger.info("duplicate-dialogue audit: %d of %d chosen requeued", len(pairs), len(chosen))
    return len(pairs)


def requeue_paths(paths: list[str]) -> int:
    """Trash the picked sidecars (restorable) and search their languages again.

    Only sidecars the audit still reports in a group count, so the request cannot name
    an arbitrary file. That is re-checked on the series of the picked files alone, and
    without the scan's file cap: a full library pass inside the request was slow, and
    with a cold cache (after a restart) it stopped at the cap and dropped picks without
    a word. At least one member of an undecided group always stays: the group cannot
    say which of them is the real one.
    """
    picked = set(paths)
    if not picked:
        return 0
    chosen: list[DuplicateMember] = []
    language_of: dict[str, str] = {}
    for group in _scan(_series_of(picked), None, len(picked) * _CACHE_LIMIT).groups:
        take = [m for m in group.members if m.sidecar in picked]
        if group.undecided and len(take) == len(group.members):
            keep = min(take, key=lambda m: (m.modified_at, m.sidecar))
            take = [m for m in take if m is not keep]
        chosen.extend(take)
        language_of.update({m.sidecar: group.language for m in group.members})
    if len(chosen) < len(picked):
        logger.info(
            "duplicate-dialogue audit: %d of %d picked files are no longer in a group",
            len(picked) - len(chosen),
            len(picked),
        )
    return _requeue(chosen, language_of)
