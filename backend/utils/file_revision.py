"""Fresh content checks for library files that may change outside Sublarr."""

from __future__ import annotations

import errno
import hashlib
import os
import stat


def regular_stat(path: str) -> os.stat_result:
    """Never use a link or block on a FIFO where a regular file was expected."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        raise OSError(errno.EINVAL, "Expected a regular file", path)
    return info


def file_sha256(path: str) -> str:
    """Read the actual bytes, rejecting a concurrent rewrite or path substitution."""
    before = regular_stat(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened) or not stat.S_ISREG(opened.st_mode):
            raise OSError(errno.EBUSY, "File changed before reading", path)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    after = regular_stat(path)
    if (
        not os.path.samestat(before, after)
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_ctime_ns != after.st_ctime_ns
    ):
        raise OSError(errno.EBUSY, "File changed while reading", path)
    return digest


def require_content(path: str, expected: str) -> None:
    if file_sha256(path) != expected:
        raise OSError(errno.EBUSY, "File contents changed", path)


VideoRevision = tuple[int, int, int, int, str, int]
_VIDEO_BLOCK = 64 * 1024


def video_revision(path: str) -> VideoRevision:
    """Combine file identity with bounded reads for multi-GB containers.

    ctime can stay unchanged on coarse clocks. Include the header, middle
    and end, covering small files in full. Keep ctime last so a backup
    hard link's expected ctime change can be checked separately.
    """
    st = regular_stat(path)
    digest = hashlib.sha256()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(st, os.fstat(stream.fileno())):
            raise OSError(errno.EBUSY, "Video changed during inspection", path)
        last = max(0, st.st_size - _VIDEO_BLOCK)
        for offset in sorted({0, last // 2, last}):
            stream.seek(offset)
            digest.update(stream.read(_VIDEO_BLOCK))
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, digest.hexdigest(), st.st_ctime_ns
