"""Real before/after examples for the risk dialog, computed read-only on the user's library.

For an automation that rewrites or deletes subtitle data, the dialog shows up to three
examples taken from the user's own files. Each example runs the *existing* processing or
detection function in dry mode on text read from a sidecar: nothing is written, moved or
deleted. Work is bounded (``MAX_FILES`` sidecars, ``TIME_BUDGET_S`` seconds) and the
answer is cached for ``CACHE_TTL_S`` seconds per ``(kind, limit)``.

Kinds without a meaningful dry run (``upgrade_quarantine_sidecars`` needs a real video
upgrade event, ``auto_sync_after_download`` needs the audio of the video) answer an empty
list; the dialog then shows its explanation text.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from services import risk_gate

logger = logging.getLogger(__name__)

MAX_FILES = 200
TIME_BUDGET_S = 2.0
CACHE_TTL_S = 60.0
MAX_EXAMPLES = 3
_SNIPPET_CHARS = 160
_TEXT_EXTS = (".srt", ".ass", ".ssa")
_REMOVED = "(line removed)"

_cache: dict[tuple[str, int], tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _clip(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= _SNIPPET_CHARS else text[: _SNIPPET_CHARS - 1] + "…"


class _Scan:
    """Counts the files and the time one request may spend."""

    def __init__(self) -> None:
        self.scanned = 0
        self._deadline = time.monotonic() + TIME_BUDGET_S

    def spent(self) -> bool:
        return self.scanned >= MAX_FILES or time.monotonic() > self._deadline

    def sidecars(self) -> Iterator[tuple[str, str]]:
        """``(video, sidecar)`` pairs of the library: text sidecars inside the media path."""
        from config import get_settings
        from security_utils import is_safe_path
        from services.library_videos import iter_library_videos
        from services.sidecar_scan import scan_subtitle_sidecars

        media_path = getattr(get_settings(), "media_path", "/media")
        for video in iter_library_videos():
            if self.spent():
                return
            if not is_safe_path(video.path, media_path):
                continue
            for sidecar in scan_subtitle_sidecars(video.path):
                path = sidecar.get("path") or ""
                if sidecar.get("combined") or not path.lower().endswith(_TEXT_EXTS):
                    continue
                if not is_safe_path(path, media_path):
                    continue
                if self.spent():
                    return
                self.scanned += 1
                yield video.path, path


Example = dict[str, str]


def _mod_examples(mod_name: str, limit: int, scan: _Scan) -> list[Example]:
    """Dry-run one post-processing mod (``apply_mods(dry_run=True)``) on the sidecars."""
    from services.processing_pipeline import _build_pipeline_mods, _is_processing_exempt_sidecar
    from subtitle_processor import apply_mods

    mods = _build_pipeline_mods({mod_name: True})
    out: list[Example] = []
    for _video, path in scan.sidecars():
        if _is_processing_exempt_sidecar(path):
            continue
        try:
            changes = apply_mods(path, mods, dry_run=True).changes
        except Exception as exc:  # noqa: BLE001 — an unreadable file is just no example
            logger.debug("automation examples: %s skipped: %s", path, exc)
            continue
        if changes:
            change = changes[0]
            out.append(
                {
                    "label": os.path.basename(path),
                    "before": _clip(change.original_text),
                    "after": _clip(change.modified_text) or _REMOVED,
                }
            )
            if len(out) >= limit:
                break
    return out


def _common_fixes(limit: int, scan: _Scan) -> list[Example]:
    return _mod_examples("common_fixes", limit, scan)


def _hi_removal(limit: int, scan: _Scan) -> list[Example]:
    return _mod_examples("hi_removal", limit, scan)


def _credit_removal(limit: int, scan: _Scan) -> list[Example]:
    return _mod_examples("credit_removal", limit, scan)


def _first_changed_line(before: str, after: str) -> tuple[str, str] | None:
    for old, new in zip(before.splitlines(), after.splitlines(), strict=False):
        if old != new:
            return old, new
    return None


def _health_fix(limit: int, scan: _Scan) -> list[Example]:
    """What the nightly sweep would repair: leaked ASS escapes, wrong encoding."""
    from services.subtitle_health.fixers.reencode import reencode_bytes
    from services.subtitle_health.fixers.repair_escapes import repair_text
    from services.subtitle_health.text_utils import decode_with_confidence

    out: list[Example] = []
    for _video, path in scan.sidecars():
        if not path.lower().endswith(".srt"):
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            text, encoding, _conf = decode_with_confidence(raw)
        except OSError:
            continue
        diff = _first_changed_line(text, repair_text(text, "srt"))
        if diff:
            out.append(
                {"label": os.path.basename(path), "before": _clip(diff[0]), "after": _clip(diff[1])}
            )
        elif reencode_bytes(raw) != raw:
            out.append(
                {
                    "label": os.path.basename(path),
                    "before": f"encoding {encoding}, mixed line endings or BOM",
                    "after": "clean UTF-8, one line ending style",
                }
            )
        if len(out) >= limit:
            break
    return out


def _sparse_sidecars(limit: int, scan: _Scan) -> list[Example]:
    """Full sidecars with signs/credits only: automatic repair treats them as missing."""
    from subtitle_dialogue import sparse_sidecar_reason

    out: list[Example] = []
    for video, path in scan.sidecars():
        reason = sparse_sidecar_reason(path, video)
        if reason:
            out.append(
                {
                    "label": os.path.basename(path),
                    "before": f"kept as the subtitle ({reason})",
                    "after": "treated as missing, a full subtitle is searched and replaces it",
                }
            )
            if len(out) >= limit:
                break
    return out


def _cleanup_after_extract(limit: int, scan: _Scan) -> list[Example]:
    """Sidecars the post-extract cleanup would move to the trash (keep-language list)."""
    from config import get_settings
    from config_language_data import _REVERSE_LANGUAGE_TAGS, normalize_language_code

    settings = get_settings()
    keep = {
        normalize_language_code(code.strip())
        for code in (getattr(settings, "auto_cleanup_keep_languages", "") or "").split(",")
        if code.strip()
    }
    keep.discard("")
    if not keep:
        return []
    out: list[Example] = []
    for _video, path in scan.sidecars():
        from subtitle_filename import parse_subtitle_filename

        parsed = parse_subtitle_filename(path)
        lang = (parsed.language if parsed else "") or ""
        if lang.lower() in _REVERSE_LANGUAGE_TAGS and normalize_language_code(lang) not in keep:
            out.append(
                {
                    "label": os.path.basename(path),
                    "before": f"subtitle file in language '{lang}' next to the video",
                    "after": "moved to the trash (language not on the keep list)",
                }
            )
            if len(out) >= limit:
                break
    return out


_COMPUTERS: dict[str, Callable[[int, _Scan], list[Example]]] = {
    "auto_process_common_fixes": _common_fixes,
    "auto_process_hi_removal": _hi_removal,
    "auto_process_credit_removal": _credit_removal,
    "subtitle_health_auto_fix": _health_fix,
    "auto_repair_enabled": _sparse_sidecars,
    "auto_cleanup_after_extract": _cleanup_after_extract,
}


def known_kind(kind: str) -> bool:
    return kind in risk_gate.DESTRUCTIVE_SETTINGS


def compute(kind: str, limit: int = MAX_EXAMPLES) -> dict[str, Any]:
    """``{"examples": [...], "scanned": n}`` for ``kind``; cached for ``CACHE_TTL_S``."""
    limit = max(1, min(int(limit), MAX_EXAMPLES))
    key = (kind, limit)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_TTL_S:
        return hit[1]
    computer = _COMPUTERS.get(kind)
    scan = _Scan()
    examples: list[Example] = []
    if computer is not None:
        try:
            examples = computer(limit, scan)[:limit]
        except Exception:  # noqa: BLE001 — examples are advisory; the dialog shows its text
            logger.exception("automation examples for %s failed", kind)
    result = {"examples": examples, "scanned": scan.scanned}
    with _cache_lock:
        _cache[key] = (now, result)
    return result
