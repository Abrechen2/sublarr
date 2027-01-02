"""Streaming enumeration of foreign-track sweep candidates.

The old path called ``_video_files(root)``, which returned a complete list of
every video in the library — 754 s on the production library before the first
file was touched, and include/exclude scoping applied only afterwards. This
streams instead: candidates are yielded one at a time, and scoping is applied
per file as the walk goes, so the caller starts probing before the walk
finishes.

This does *not* prune the directory walk itself. ``_safe_walk`` (shared with
other cleanup rules) only yields ``(dirpath, filenames)`` — it does not expose
the ``dirs`` list a caller would need to mutate to stop ``os.walk`` from
descending into scoped-out subdirectories. So a scoped run still visits every
directory in the tree; what scoping skips is the per-file work — the
``os.stat`` here and the ffprobe call downstream — which is where the real
cost lives (754 s of walk vs. 2825 s of probing on the production library).
A scoped run is therefore cheaper than an unscoped one, but it does not avoid
paying the walk's own traversal cost.
"""

import logging
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass

from remux import REMUX_TEMP_PREFIX

logger = logging.getLogger(__name__)

# Before its work files had a prefix, a remux used a bare mkstemp: "tmp" + 8
# random characters. Such a name is worth skipping, but it proves nothing about
# the owner, so it is never a reason to delete the file.
_LEGACY_MKSTEMP_RE = re.compile(r"^tmp[a-z0-9_]{8}$")


def _is_own_remux_temp(basename: str) -> bool:
    """True when ``basename`` carries the prefix only our remux gives a file."""
    return basename.startswith(REMUX_TEMP_PREFIX)


def _looks_like_remux_temp(basename: str) -> bool:
    """True for our work files and for names an old remux could have left."""
    stem = os.path.splitext(basename)[0]
    return _is_own_remux_temp(basename) or bool(_LEGACY_MKSTEMP_RE.match(stem))


def _scope_root(root: str, sub: str) -> str:
    return os.path.normpath(os.path.join(root, sub))


def _in_scope(path: str, root: str, include_paths: list[str], exclude_paths: list[str]) -> bool:
    norm = os.path.normpath(path)
    for sub in exclude_paths:
        scoped = _scope_root(root, sub)
        if norm == scoped or norm.startswith(scoped + os.sep):
            return False
    if not include_paths:
        return True
    for sub in include_paths:
        scoped = _scope_root(root, sub)
        if norm == scoped or norm.startswith(scoped + os.sep):
            return True
    return False


@dataclass(frozen=True)
class SweepScope:
    """Which files the sweep may touch: paths below ``root`` and a size cap.

    The walk applies it to find candidates; probe and strip apply it again to
    the worklist, because rows from an older walk were admitted under an
    older scope (prod 2026-09-28: a narrowed scope left 4K films from the
    previous walk in the worklist, and the sweep remuxed them).
    """

    root: str
    include_paths: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()
    max_size_bytes: int = 0

    def admits(self, path: str, size_bytes: int) -> bool:
        if self.max_size_bytes and size_bytes > self.max_size_bytes:
            return False
        return _in_scope(path, self.root, list(self.include_paths), list(self.exclude_paths))


def _may_descend(
    dirpath: str, root: str, include_paths: list[str], exclude_paths: list[str]
) -> bool:
    """Whether files under ``dirpath`` should be processed.

    This does not stop the walk from entering ``dirpath`` — ``_safe_walk``
    gives no way to do that — it only decides whether this generator does the
    per-file work (stat, remux-temp check, yield) for files found there. An
    included subtree's ancestors must still return ``True`` here, or the
    generator would refuse to process the subtree itself once the walk (which
    always descends regardless) reaches it — so a directory that is a prefix
    of an include path is kept.
    """
    norm = os.path.normpath(dirpath)
    for sub in exclude_paths:
        scoped = _scope_root(root, sub)
        if norm == scoped or norm.startswith(scoped + os.sep):
            return False
    if not include_paths:
        return True
    for sub in include_paths:
        scoped = _scope_root(root, sub)
        if norm.startswith(scoped + os.sep) or norm == scoped or scoped.startswith(norm + os.sep):
            return True
    return False


def iter_video_files(
    root: str,
    include_paths: list[str],
    exclude_paths: list[str],
    min_age_s: int,
    now: float,
    max_size_bytes: int = 0,
    unreadable: list[str] | None = None,
) -> Iterator[tuple[str, int, float]]:
    """Yield ``(path, size_bytes, mtime)`` for every sweep candidate.

    Skips abandoned remux temp files and anything modified within the last
    ``min_age_s`` seconds, so an in-flight import is never probed mid-write.

    ``max_size_bytes`` (0 = no limit) drops files above the size. It filters
    here rather than at strip time so an excluded file never enters the
    generation at all — it is not counted as affected, not probed, and does
    not sit in the state file waiting for a turn that must not come.

    ``unreadable`` collects folders and files the walk could not read (see
    ``_safe_walk``).
    """
    from services.cleanup_executors import VIDEO_EXTENSIONS, _safe_walk

    include_paths = [p for p in (include_paths or []) if p]
    exclude_paths = [p for p in (exclude_paths or []) if p]

    for dirpath, filenames in _safe_walk(root, unreadable):
        if not _may_descend(dirpath, root, include_paths, exclude_paths):
            continue
        for fname in filenames:
            if os.path.splitext(fname)[1].lower() not in VIDEO_EXTENSIONS:
                continue
            if _looks_like_remux_temp(fname):
                continue
            full = os.path.join(dirpath, fname)
            if not _in_scope(full, root, include_paths, exclude_paths):
                continue
            try:
                st = os.stat(full)
            except OSError:
                if unreadable is not None:
                    unreadable.append(full)
                continue
            if min_age_s and (now - st.st_mtime) < min_age_s:
                continue
            if max_size_bytes and st.st_size > max_size_bytes:
                continue
            yield full, st.st_size, st.st_mtime


def sweep_stale_temp_files(root: str, max_age_s: int, now: float) -> int:
    """Delete abandoned remux temp files older than ``max_age_s``.

    A remux in flight writes into one of these, so only clearly-dead ones are
    removed. The walk covers the whole media root and the delete is final, so
    only a video file with our own prefix qualifies. A ``tmp*`` name does not:
    it can be the user's own film. Returns the number deleted.
    """
    from services.cleanup_executors import VIDEO_EXTENSIONS, _safe_walk

    removed = 0
    for dirpath, filenames in _safe_walk(root):
        for fname in filenames:
            if os.path.splitext(fname)[1].lower() not in VIDEO_EXTENSIONS:
                continue
            if not _is_own_remux_temp(fname):
                continue
            full = os.path.join(dirpath, fname)
            try:
                if (now - os.stat(full).st_mtime) < max_age_s:
                    continue
                os.unlink(full)
                removed += 1
                logger.info("Removed abandoned remux temp file %s", full)
            except OSError as exc:
                logger.debug("Could not remove temp file %s: %s", full, exc)
    return removed
