"""Atomic file-write helpers.

A crash (OOM, SIGKILL, power loss) between ``open(path, "w")`` and the final
flush leaves a truncated/half-written file on disk. For subtitle sidecars that
means a corrupt ``.srt``/``.ass`` silently replacing a previously-good one.

These helpers write to a temporary file in the *same directory* as the target
and then ``os.replace`` it into place. ``os.replace`` is atomic on POSIX and on
Windows when source and destination are on the same volume, so a reader either
sees the complete old file or the complete new one — never a partial write.

This mirrors the proven pattern already used by the remux pipeline
(tmp → verify → ``os.replace``).
"""

import contextlib
import errno
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable

from utils.file_revision import file_sha256, regular_stat, require_content

__all__ = [
    "atomic_copyfile",
    "atomic_write_bytes",
    "atomic_write_via",
    "atomic_save_subs",
    "move_no_replace",
    "sweep_orphaned_temps",
]

logger = logging.getLogger(__name__)

# Hidden, and unmistakably ours — which is what lets sweep_orphaned_temps
# delete by pattern. The remux pipeline uses a longer prefix and sweeps its own
# (multi-gigabyte) temps; this sweep leaves those alone.
_TEMP_PREFIX = ".sublarr-"
_REMUX_TEMP_PREFIX = ".sublarr-remux-"

# A subtitle write finishes in seconds; anything this old belongs to a process
# that is gone. The margin protects a second worker writing into the same
# directory right now.
_ORPHAN_MAX_AGE_SECONDS = 6 * 60 * 60

# Before the prefix existed, extraction used a bare mkstemp: "tmp" + 8 random
# characters. Those are only reclaimed when empty — ffmpeg killed before its
# first write — because a non-empty one is not provably ours.
_LEGACY_MKSTEMP_RE = re.compile(r"^tmp[a-z0-9_]{8}\.(srt|ass|ssa|vtt|sub)$", re.IGNORECASE)

# One sweep per directory per interval. Every atomic write called it, so a
# directory with N entries cost N stat calls per write — expensive on SMB/NFS.
_SWEEP_INTERVAL_S = 300
_swept_at: dict[str, float] = {}
_swept_lock = threading.Lock()


def _now() -> float:
    return time.monotonic()


def _current_umask() -> int:
    """Read the process umask without permanently changing it."""
    cur = os.umask(0o022)
    os.umask(cur)
    return cur


def _make_world_readable(path: str) -> None:
    """Relax a ``mkstemp`` file (created 0600) to 0644 minus the current umask.

    ``tempfile.mkstemp`` always creates the temp file 0600 regardless of umask,
    so a sidecar moved into place from it is unreadable by the media server
    (Emby/Jellyfin) and any other user. Match what a plain ``open()`` would have
    produced instead. Mirrors ``services.subtitle_health.fixers.common``.
    """
    with contextlib.suppress(OSError):
        os.chmod(path, 0o644 & ~_current_umask())


def _same_dir_tempfile(target_path: str) -> tuple[int, str]:
    """Create a temp file next to ``target_path`` and return (fd, tmp_path).

    The temp file keeps the target's extension (e.g. ``.ass``/``.srt``) so
    libraries that infer a format from the file suffix — pysubs2's
    ``SSAFile.save`` does exactly this when no ``format_`` is passed — behave
    the same when writing the temp file as they would the final path.
    """
    target_dir = os.path.dirname(os.path.abspath(target_path)) or "."
    ext = os.path.splitext(target_path)[1] or ".tmp"
    # Every writer passes through here, so a temp orphaned by a killed process
    # is reclaimed the next time anything is written into that directory.
    sweep_orphaned_temps(target_dir)
    return tempfile.mkstemp(suffix=ext, prefix=_TEMP_PREFIX, dir=target_dir)


def _is_candidate_name(name: str) -> bool:
    """Cheap name-only filter, so nothing else is ever stat-ed."""
    if name.startswith(_TEMP_PREFIX):
        return not name.startswith(_REMUX_TEMP_PREFIX)
    return bool(_LEGACY_MKSTEMP_RE.match(name))


def sweep_orphaned_temps(directory: str) -> int:
    """Delete stale write temps left in ``directory``; return how many went.

    The cleanup around every atomic write unlinks its temp, but a process that
    is killed outright (container stop, host shutdown) never reaches it, and the
    temp stays next to the episode for good. Called before writing into a
    library directory, at most once per ``_SWEEP_INTERVAL_S`` per directory, and
    only files carrying our own prefix — or empty legacy ``mkstemp`` names —
    older than six hours are considered. Failures are logged and ignored.
    """
    now = _now()
    with _swept_lock:
        if now - _swept_at.get(directory, float("-inf")) < _SWEEP_INTERVAL_S:
            return 0
        _swept_at[directory] = now

    try:
        entries = list(os.scandir(directory))
    except OSError:
        return 0

    cutoff = time.time() - _ORPHAN_MAX_AGE_SECONDS
    removed = 0
    for entry in entries:
        # Name first: a media directory holds thousands of files that can never
        # be ours, and each stat is a round trip on a network share.
        if not _is_candidate_name(entry.name):
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            st = entry.stat(follow_symlinks=False)
            if st.st_mtime > cutoff:
                continue
            if not entry.name.startswith(_TEMP_PREFIX) and st.st_size != 0:
                continue  # a legacy-shaped name is only provably ours when empty
            os.unlink(entry.path)
        except OSError as exc:
            logger.warning("Could not remove orphaned temp %s: %s", entry.path, exc)
            continue
        removed += 1
        logger.info("Removed orphaned temp %s", entry.path)
    return removed


def atomic_write_bytes(
    path: str,
    data: bytes,
    *,
    replace: bool = True,
    expected_sha256: str | None = None,
    expected_link: str | None = None,
) -> None:
    """Write ``data`` to ``path`` atomically (tmp file + ``os.replace``).

    ``expected_link`` is the target of the symlink the caller found at ``path``.
    The rename replaces that link, never the file behind it, and only while
    ``path`` still is the same link.
    """
    fd, tmp_path = _same_dir_tempfile(path)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        _make_world_readable(tmp_path)
        if replace:
            if expected_sha256 is not None:
                require_content(path, expected_sha256)
            if expected_link is not None and os.readlink(path) != expected_link:
                raise OSError(errno.EBUSY, "Link changed before replacing", path)
            os.replace(tmp_path, path)
        else:
            move_no_replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def atomic_copyfile(
    src: str,
    dst: str,
    *,
    preserve_mode: bool = False,
    replace: bool = True,
    expected_sha256: str | None = None,
    before_replace: Callable[[], None] | None = None,
    source_sha256: str | None = None,
) -> None:
    """Copy ``src``'s contents onto ``dst`` atomically, ignoring ``dst``'s metadata.

    ``shutil.copy2`` onto an *existing* dst owned by another uid (the PUID
    changed over the years: 1000 in 2026-06, 99 today) writes the content and
    then dies in ``copystat``/``utime`` with ``[Errno 1] Operation not
    permitted`` — the caller sees a failure while dst is already half
    overwritten. The temp-file + ``os.replace`` route never opens dst at all;
    the rename needs only write permission on the directory.

    The optional mode copy keeps a restored video's access permissions even
    across filesystems. Sidecars retain the usual readability rules. The
    destination always gets a fresh modification time.
    """
    fd, tmp_path = _same_dir_tempfile(dst)
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out)
            out.flush()
            os.fsync(out.fileno())
        if source_sha256 is not None:
            # A corrupt or changing backup must never become the active file.
            require_content(tmp_path, source_sha256)
            require_content(src, source_sha256)
        if preserve_mode:
            shutil.copymode(src, tmp_path)
        else:
            _make_world_readable(tmp_path)
        if replace:
            if expected_sha256 is not None:
                require_content(dst, expected_sha256)
            if before_replace is not None:
                before_replace()
            os.replace(tmp_path, dst)
        else:
            move_no_replace(tmp_path, dst)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def atomic_write_via(path: str, writer: Callable[[str], None], *, replace: bool = True) -> None:
    """Atomically produce ``path`` by letting ``writer`` write a temp path.

    ``writer`` receives the temp path to write to; on success the temp file is
    atomically moved onto ``path``. Use for libraries whose save API takes a
    path string (e.g. pysubs2's ``SSAFile.save``).
    """
    fd, tmp_path = _same_dir_tempfile(path)
    os.close(fd)
    try:
        writer(tmp_path)
        _make_world_readable(tmp_path)
        if replace:
            os.replace(tmp_path, path)
        else:
            move_no_replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def atomic_save_subs(subs, path: str, **save_kwargs) -> None:
    """Atomically save a pysubs2 ``SSAFile`` to ``path``.

    Forwards ``save_kwargs`` (e.g. ``format_``, ``encoding``) to ``subs.save``.
    """
    atomic_write_via(path, lambda tmp: subs.save(tmp, **save_kwargs))


#: link() refusals that mean "this share cannot hard-link", not "dst exists".
_NO_LINK_ERRNOS = frozenset(
    {errno.EXDEV, errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}
)


def move_no_replace(src: str, dst: str) -> None:
    """Move ``src`` to ``dst`` without ever replacing a file at ``dst``.

    Raises ``FileExistsError`` when ``dst`` exists, also when it appeared a
    moment ago: an exists-check before ``shutil.move`` leaves a window in which
    a subtitle saved meanwhile is overwritten for good. A hard link (or, where
    the share cannot link, an exclusive create) fails instead of replacing.

    A symlink at ``src`` is refused: copying through it would read whatever
    it points at (the trash lives on a share users can write to).
    """
    before = regular_stat(src)
    ours = before
    try:
        os.link(src, dst, follow_symlinks=False)
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _NO_LINK_ERRNOS:
            raise
        with open(os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as reader:
            if not os.path.samestat(before, os.fstat(reader.fileno())):
                raise OSError(errno.EBUSY, "Source changed before moving", src) from exc
            writer = open(dst, "xb")  # noqa: SIM115 — closed inside the cleanup scope
            ours = os.fstat(writer.fileno())
            try:
                with writer:  # closing flushes, and can fail (disk full) as well
                    shutil.copyfileobj(reader, writer)
                    writer.flush()
                    os.fsync(writer.fileno())
            except BaseException:
                _remove_if_ours(dst, ours)
                raise
        # A writer can replace either name during the copy. Never remove the
        # only good copy or apply its metadata to somebody else's file.
        _check_move_pair(src, dst, before, ours)
        copied = file_sha256(src)
        require_content(dst, copied)
        with contextlib.suppress(OSError):
            shutil.copystat(src, dst, follow_symlinks=False)
        # copystat itself can hide the time of a concurrent in-place edit.
        # Check both copies, then catch a rewrite during the other read.
        published = regular_stat(dst)
        require_content(src, copied)
        require_content(dst, copied)
        if (
            regular_stat(src).st_ctime_ns != before.st_ctime_ns
            or regular_stat(dst).st_ctime_ns != published.st_ctime_ns
        ):
            raise OSError(errno.EBUSY, "File changed during copy", src)
    _check_move_pair(src, dst, before, ours)
    os.remove(src)


def _check_move_pair(src: str, dst: str, before: os.stat_result, ours: os.stat_result) -> None:
    current = regular_stat(src)
    if (
        not os.path.samestat(before, current)
        or before.st_size != current.st_size
        or before.st_mtime_ns != current.st_mtime_ns
        or not os.path.samestat(ours, regular_stat(dst))
    ):
        raise OSError(errno.EBUSY, "File changed during move", src)


def _remove_if_ours(path: str, ours: os.stat_result) -> None:
    """Remove the half-copied ``path`` unless another file has replaced it since."""
    with contextlib.suppress(OSError):
        now = os.lstat(path)
        if (now.st_dev, now.st_ino) == (ours.st_dev, ours.st_ino):
            os.remove(path)
