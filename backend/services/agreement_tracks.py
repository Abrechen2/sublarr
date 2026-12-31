"""The spoken lines of a video's sidecars and embedded text tracks, for the agreement audit.

A sidecar is read from its file. An embedded track is extracted with ffmpeg to a
temporary file, never into the library: about ten seconds per track on a NAS, so its
line times are cached by the video's mtime and size, in memory and in a file under
the config directory. A restart, and the next pass, continue from there.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from dataclasses import dataclass

from services.agreement_evidence import Track

logger = logging.getLogger(__name__)

#: Fewer spoken lines than this say too little about an episode.
MIN_LINES = 60
#: Lines kept per embedded track for the text tiebreaker (memory only).
HEAD_LINES = 30
#: Remembered embedded tracks; the cache is dropped when it grows past this.
_CACHE_LIMIT = 50000
#: Newly extracted tracks after which the cache file is written during a pass.
SAVE_EVERY = 50
CACHE_FILE = "language_agreement_tracks.json"
#: Saved line times are whole centiseconds.
_CS = 100

#: Returned for a track that was not read because the pass has spent its extractions.
PENDING = object()


@dataclass(frozen=True)
class EmbeddedLines:
    starts: tuple[float, ...]
    visible: int
    is_ass: bool
    #: First lines, for the text tiebreaker; empty for a track loaded from the file.
    head: tuple[str, ...] = ()


_streams_cache: dict[tuple[str, int, int], list[dict]] = {}
_lines_cache: dict[tuple[str, int, int, int], EmbeddedLines | None] = {}
_cache_lock = threading.Lock()
_cache_loaded = False
_unsaved = 0


def clear_cache() -> None:
    """Forget every embedded track, also the saved ones (tests)."""
    global _cache_loaded, _unsaved
    with _cache_lock:
        _streams_cache.clear()
        _lines_cache.clear()
        _cache_loaded = True  # an emptied cache is not refilled from the file
        _unsaved = 0


def _cache_path() -> str | None:
    try:
        from config import get_settings

        folder = getattr(get_settings(), "config_dir", None)
    except Exception as exc:  # noqa: BLE001 — no settings: the cache stays in memory
        logger.debug("language-agreement audit: no config dir: %s", exc)
        return None
    return os.path.join(folder, "cache", CACHE_FILE) if folder else None


def load_cache() -> int:
    """Read the saved embedded tracks (once per process). Returns how many are known."""
    global _cache_loaded
    with _cache_lock:
        if _cache_loaded:
            return len(_lines_cache)
        _cache_loaded = True
    path = _cache_path()
    if not path or not os.path.isfile(path):
        return 0
    try:
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        entries = {}
        for raw_key, value in saved.get("tracks", {}).items():
            name, mtime, size, index = raw_key.rsplit("|", 3)
            entries[(name, int(mtime), int(size), int(index))] = (
                EmbeddedLines(tuple(cs / _CS for cs in value[2]), int(value[0]), bool(value[1]))
                if value
                else None
            )
    except (OSError, ValueError, TypeError, IndexError) as exc:
        logger.warning("language-agreement audit: track cache unreadable: %s", exc)
        return 0
    with _cache_lock:
        for key, value in entries.items():
            _lines_cache.setdefault(key, value)
        return len(_lines_cache)


def save_cache(*, force: bool = False) -> bool:
    """Write the embedded tracks next to the database. False when nothing was written."""
    global _unsaved
    if not _unsaved and not force:
        return False
    path = _cache_path()
    if not path:
        return False
    with _cache_lock:
        tracks = {
            "|".join(map(str, key)): (
                [v.visible, int(v.is_ass), [round(t * _CS) for t in v.starts]] if v else None
            )
            for key, v in _lines_cache.items()
        }
        _unsaved = 0
    try:
        from utils.atomic_write import atomic_write_bytes

        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_bytes(path, json.dumps({"version": 1, "tracks": tracks}).encode("utf-8"))
    except OSError as exc:
        logger.warning("language-agreement audit: cannot save the track cache: %s", exc)
        return False
    return True


def unsaved() -> int:
    return _unsaved


def _spoken(content: bytes):
    """``(sorted distinct start times, lines, visible, is ASS)`` or None."""
    from services.duplicate_dialogue_audit import spoken_lines

    found = spoken_lines(content)
    if found is None:
        return None
    lines, visible, is_ass = found
    lines = sorted(set(lines))
    starts = tuple(sorted({start / 1000.0 for start, _text in lines}))
    return starts, lines, visible, is_ass


def sidecar_tracks(video: str) -> list[Track]:
    """One track per language: the plain full sidecar with the most spoken lines."""
    from config_language_data import normalize_language_code
    from services.sidecar_scan import scan_subtitle_sidecars

    best: dict[str, Track] = {}
    for sidecar in scan_subtitle_sidecars(video):
        if sidecar.get("modifier") or not sidecar.get("language") or sidecar.get("combined"):
            continue
        try:
            with open(sidecar["path"], "rb") as fh:
                content = fh.read()
            found = _spoken(content)
        except OSError:
            continue
        if found is None or len(found[0]) < MIN_LINES:
            continue
        starts, lines, visible, is_ass = found
        lang = normalize_language_code(sidecar["language"])
        if lang in best and len(starts) <= best[lang].lines:
            continue
        digest = hashlib.blake2b(
            "\n".join(f"{start // _CS}|{text}" for start, text in lines).encode("utf-8"),
            digest_size=16,
        ).hexdigest()
        best[lang] = Track(
            language=lang,
            starts=starts,
            visible=visible,
            path=sidecar["path"],
            is_ass=is_ass,
            digest=digest,
            sha256=hashlib.sha256(content).hexdigest(),
        )
    return [best[lang] for lang in sorted(best)]


def video_stamp(video: str) -> tuple[str, int, int] | None:
    try:
        st = os.stat(video)
    except OSError:
        return None
    return video, st.st_mtime_ns, st.st_size


def _is_full_stream(stream: dict) -> bool:
    """False for a track the title marks as signs, forced or songs only: it is no
    witness of the full dialogue even when its disposition says nothing."""
    from services.subtitle_signs import classify_stream

    info = {
        "tags": {"title": stream.get("title") or ""},
        "disposition": {"forced": 1 if stream.get("forced") else 0},
    }
    return classify_stream(info) == "full"


def text_streams(stamp: tuple[str, int, int]) -> list[dict]:
    """The video's subtitle streams (text codecs, not forced), cached by mtime and size."""
    from services.subtitle_health.raw_io import is_text_codec, list_subtitle_streams

    with _cache_lock:
        if stamp in _streams_cache:
            return _streams_cache[stamp]
    streams = [
        s
        for s in list_subtitle_streams(stamp[0])
        if is_text_codec(s["codec"]) and not s.get("forced") and _is_full_stream(s)
    ]
    with _cache_lock:
        if len(_streams_cache) >= _CACHE_LIMIT:
            _streams_cache.clear()
        _streams_cache[stamp] = streams
    return streams


def embedded_lines(stamp: tuple[str, int, int], stream: dict, budget: list[int]):
    """The spoken lines of one embedded track: :class:`EmbeddedLines`, None (unreadable
    or short) or :data:`PENDING` (the pass has no extraction left; not cached)."""
    global _unsaved
    from services.subtitle_health.raw_io import extract_track_raw

    key = (*stamp, stream["sub_index"])
    with _cache_lock:
        if key in _lines_cache:
            return _lines_cache[key]
    if budget[0] <= 0:
        return PENDING
    budget[0] -= 1
    value = None
    try:
        found = _spoken(extract_track_raw(stamp[0], stream["sub_index"], stream["codec"]))
        if found and len(found[0]) >= MIN_LINES:
            starts, lines, visible, is_ass = found
            head = tuple(text for _start, text in lines[:HEAD_LINES])
            value = EmbeddedLines(starts, visible, is_ass, head)
    except Exception as exc:  # noqa: BLE001 — an unreadable track is no witness
        logger.debug(
            "language-agreement audit: track %s of %s: %s", stream["sub_index"], stamp[0], exc
        )
    with _cache_lock:
        if len(_lines_cache) >= _CACHE_LIMIT:
            _lines_cache.clear()
        _lines_cache[key] = value
        _unsaved += 1
    return value


def embedded_cached(video: str) -> bool:
    """Whether every text track of ``video`` is already known (no extraction needed)."""
    stamp = video_stamp(video)
    if stamp is None:
        return True
    try:
        streams = text_streams(stamp)
    except Exception as exc:  # noqa: BLE001 — no probe: there is nothing to extract
        logger.debug("language-agreement audit: no streams for %s: %s", video, exc)
        return True
    with _cache_lock:
        return all((*stamp, s["sub_index"]) in _lines_cache for s in streams)


def embedded_tracks(video: str, budget: list[int]) -> tuple[list[Track], bool]:
    """``(tracks, pending)``: the full text tracks of the video, in stream order.

    ``pending`` is True when a track could not be read because ``budget`` (a
    one-element list of extractions left) is spent: the video has no verdict yet.
    """
    from config_language_data import normalize_language_code

    stamp = video_stamp(video)
    if stamp is None:
        return [], False
    tracks: list[Track] = []
    pending = False
    for stream in text_streams(stamp):
        found = embedded_lines(stamp, stream, budget)
        if found is PENDING:
            pending = True
        elif found is not None:
            lang = stream.get("lang") or "und"
            tracks.append(
                Track(
                    language=lang if lang == "und" else normalize_language_code(lang),
                    starts=found.starts,
                    visible=found.visible,
                    stream=stream["sub_index"],
                    is_ass=found.is_ass,
                )
            )
    return tracks, pending


def mp4_timing_track(video: str) -> Track | None:
    """Decode a sole full mov_text track for timing previews, never raw health checks."""
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from ass_probe import extract_subtitle_stream
    from services.subtitle_health.raw_io import list_subtitle_streams

    if Path(video).suffix.lower() not in {".mp4", ".m4v", ".mov"}:
        return None
    stamp = video_stamp(video)
    if not stamp or text_streams(stamp):
        return None
    candidates = [
        s
        for s in list_subtitle_streams(video)
        if s["codec"] == "mov_text" and not s.get("forced") and _is_full_stream(s)
    ]
    if len(candidates) != 1:
        return None
    stream = candidates[0]
    with TemporaryDirectory(prefix="studio-timed-text-") as work:
        path = Path(work, "reference.srt")
        extract_subtitle_stream(video, stream, str(path))
        if path.stat().st_size > 8 * 1024**2 or stamp != video_stamp(video):
            return None
        found = _spoken(path.read_bytes())
    if not found or len(found[0]) < MIN_LINES:
        return None
    starts, _, visible, is_ass = found
    return Track(
        language=stream.get("lang") or "und",
        starts=starts,
        visible=visible,
        stream=stream["sub_index"],
        is_ass=is_ass,
    )


def embedded_head(video: str, stream_index: int) -> list[str]:
    """First spoken lines of an embedded track already extracted by this process."""
    stamp = video_stamp(video)
    with _cache_lock:
        cached = _lines_cache.get((*stamp, stream_index)) if stamp else None
    return list(cached.head) if cached else []
