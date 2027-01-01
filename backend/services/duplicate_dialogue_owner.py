"""Find the episode that owns a group of copied dialogue, across subtitle formats.

A group of the duplicate-dialogue audit holds sidecars of one format whose spoken
lines are the same. When no download history decides it, the true owner may still be
in the library under another format: season 1 episode 13 with an ``.srt`` while its
copies in season 2 are ``.ass``. The fingerprint of the audit includes line timing,
which differs between two releases of one episode, so it cannot link them. The words
alone can: two files of one episode share almost all of their four-word runs, and two
episodes share almost none.

An owner is named only when exactly one candidate holds nearly all of the group's runs,
so a recap or a shared opening never names one.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Iterable

logger = logging.getLogger(__name__)

#: Words per run.
SHINGLE_WORDS = 4
#: Share of the group's runs the owner must contain.
MIN_CONTAINMENT = 0.8
#: No other candidate may come near it.
MAX_RUNNER_UP = 0.3
#: Candidates read per group; a series with more sidecars of the other format is left alone.
MAX_CANDIDATES = 400
#: Remembered run sets (by file revision); dropped when it grows past this.
_CACHE_LIMIT = 2000

_cache: dict[tuple, frozenset[int] | None] = {}
_lock = threading.Lock()


def _runs(path: str) -> frozenset[int] | None:
    from services.duplicate_dialogue_audit import MIN_DECIDABLE_LINES, spoken_lines

    try:
        with open(path, "rb") as fh:
            found = spoken_lines(fh.read())
    except OSError:
        return None
    if found is None or len(found[0]) < MIN_DECIDABLE_LINES:
        return None
    words = " ".join(text for _start, text in found[0]).split()
    return frozenset(
        int.from_bytes(
            hashlib.blake2b(
                " ".join(words[i : i + SHINGLE_WORDS]).encode(), digest_size=8
            ).digest(),
            "big",
        )
        for i in range(max(len(words) - SHINGLE_WORDS + 1, 0))
    )


def text_runs(path: str, revision: tuple) -> frozenset[int] | None:
    """The word runs of a sidecar, remembered per file revision."""
    key = (path, *revision)
    with _lock:
        if key in _cache:
            return _cache[key]
    value = _runs(path)
    with _lock:
        if len(_cache) >= _CACHE_LIMIT:
            _cache.clear()
        _cache[key] = value
    return value


def foreign_owner(group_path: str, group_revision: tuple, candidates: Iterable) -> object | None:
    """The one candidate whose text holds the group's, or None.

    ``candidates`` are ``(item, path, revision)`` of sidecars in another format, none of
    them from a video of the group; the item of the winner is returned.
    """
    sample = text_runs(group_path, group_revision)
    if not sample:
        return None
    scored = []
    for count, (item, path, revision) in enumerate(candidates):
        if count >= MAX_CANDIDATES:
            logger.debug("duplicate owner: candidate cap reached for %s", group_path)
            return None
        runs = text_runs(path, revision)
        if runs:
            scored.append((len(sample & runs) / len(sample), item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    if not scored or scored[0][0] < MIN_CONTAINMENT:
        return None
    if len(scored) > 1 and scored[1][0] > MAX_RUNNER_UP:
        return None
    return scored[0][1]
