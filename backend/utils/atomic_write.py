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

Acting on a file another program may be writing (moving it, removing it,
replacing known content) follows one rule: **take it, check it, publish it.**
A check on the path proves nothing about the moment after it. So the file is
renamed to a hidden name beside it (one atomic step every share has, hard links
or not), the *parked* bytes are checked, and the target name is created
exclusively: a hard link, or a finished copy beside it that is renamed without
replacing. Whatever does not match goes back untouched. ``move_no_replace``,
``remove_exact`` and every ``expected_sha256`` write work this way, and
``utils.move_journal`` notes each of them first, so a crash in between is
finished or taken back by ``recover_interrupted_moves``.

Taking back removes only a file we know we created: this call did, it is a hard
link of the parked one, or the journal holds our claim on it. What merely looks
like our copy, or like the start of it, belongs to somebody else and stays.
"""

import contextlib
import ctypes
import errno
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass

from utils import move_journal
from utils.file_revision import file_sha256, regular_stat, require_content

__all__ = [
    "atomic_copyfile",
    "atomic_write_bytes",
    "atomic_write_via",
    "atomic_save_subs",
    "move_no_replace",
    "recover_interrupted_moves",
    "remove_exact",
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

    With ``expected_sha256`` only those bytes are replaced: a file changed since
    stays as it is and ``OSError`` is raised.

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
        known = _LINK + expected_link if expected_link is not None else expected_sha256
        _install(tmp_path, path, replace=replace, expected=known)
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
        if before_replace is not None:
            before_replace()
        _install(tmp_path, dst, replace=replace, expected=expected_sha256)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def atomic_write_via(
    path: str,
    writer: Callable[[str], None],
    *,
    replace: bool = True,
    expected_sha256: str | None = None,
) -> None:
    """Atomically produce ``path`` by letting ``writer`` write a temp path.

    ``writer`` receives the temp path to write to; on success the temp file is
    atomically moved onto ``path``. Use for libraries whose save API takes a
    path string (e.g. pysubs2's ``SSAFile.save``).
    """
    fd, tmp_path = _same_dir_tempfile(path)
    os.close(fd)
    try:
        writer(tmp_path)
        with open(tmp_path, "rb+") as fh:
            os.fsync(fh.fileno())
        _make_world_readable(tmp_path)
        _install(tmp_path, path, replace=replace, expected=expected_sha256)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


def atomic_save_subs(subs, path: str, *, expected_sha256: str | None = None, **save_kwargs) -> None:
    """Atomically save a pysubs2 ``SSAFile`` to ``path``.

    Forwards ``save_kwargs`` (e.g. ``format_``, ``encoding``) to ``subs.save``.
    """
    atomic_write_via(
        path, lambda tmp: subs.save(tmp, **save_kwargs), expected_sha256=expected_sha256
    )


#: link() refusals that mean "this share cannot hard-link", not "dst exists".
_NO_LINK_ERRNOS = frozenset(
    {errno.EXDEV, errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}
)


# Above this a file is identified by size and mtime: the callers move subtitles,
# and hashing a container twice would take minutes on a network share.
_HASHED_UP_TO = 64 * 1024 * 1024
_LINK = "link:"


@dataclass(frozen=True)
class _File:
    """One file on its way: from ``src`` through ``parked`` to ``dst``.

    ``identity`` is the checksum of a file (size and mtime of a big one), or
    ``_LINK`` and the target for a symlink that is replaced itself.
    """

    src: str
    parked: str
    identity: str
    dst: str | None = None
    inode: tuple[int, int] | None = None  # when equal contents are not enough


def _identity(path: str) -> str:
    st = regular_stat(path)
    if st.st_size > _HASHED_UP_TO:
        return f"{st.st_size}-{st.st_mtime_ns}"
    return file_sha256(path)


def _holds(path: str, identity: str) -> bool:
    """Whether ``path`` is a regular file with exactly these contents, or that symlink."""
    try:
        if identity.startswith(_LINK):
            return os.readlink(path) == identity.removeprefix(_LINK)
        return (file_sha256(path) if len(identity) == 64 else _identity(path)) == identity
    except OSError:
        return False


def _find_renameat2():
    """The C library's ``renameat2``, None where there is none (not Linux, old libc)."""
    try:
        call = ctypes.CDLL(None, use_errno=True).renameat2
    except (OSError, AttributeError, TypeError):
        return None
    call.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    return call


_renameat2 = _find_renameat2()
_AT_FDCWD = -100
_RENAME_NOREPLACE = 1


def _rename_no_replace(src: str, dst: str) -> None:
    """Rename in one step that fails with ``FileExistsError`` when ``dst`` exists.

    Needs no free space. Raises another ``OSError`` where the share cannot do it.
    """
    if _renameat2 is None:
        raise OSError(errno.ENOSYS, "No exclusive rename", dst)
    names = os.fsencode(src), os.fsencode(dst)
    if _renameat2(_AT_FDCWD, names[0], _AT_FDCWD, names[1], _RENAME_NOREPLACE) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), dst)  # EEXIST becomes FileExistsError


def _inode(st: os.stat_result) -> tuple[int, int]:
    return st.st_dev, st.st_ino


def _is_expected(file: _File) -> bool:
    """Whether the parked file is the one that was meant."""
    try:
        if file.inode is not None and _inode(os.lstat(file.parked)) != tuple(file.inode):
            return False
    except OSError:
        return False
    return _holds(file.parked, file.identity)


def move_no_replace(
    src: str,
    dst: str,
    *,
    expected_sha256: str | None = None,
    companions: tuple[tuple[str, str], ...] = (),
) -> None:
    """Move ``src`` to ``dst`` without ever replacing a file at ``dst``.

    Raises ``FileExistsError`` when ``dst`` exists, also when it appeared a
    moment ago. With ``expected_sha256`` only those bytes are moved. A file that
    another program saves at ``src`` or ``dst`` meanwhile is never touched.
    ``companions`` are ``(src, dst)`` pairs that move with the file, all or none.

    Whatever goes wrong, the file is at ``src`` again when this raises (or, if
    somebody took that name meanwhile, noted for ``recover_interrupted_moves``).

    A symlink at ``src`` is refused: copying through it would read whatever
    it points at (the trash lives on a share users can write to).
    """
    files = []
    for source, target in ((src, dst), *companions):
        regular_stat(source)
        if os.path.lexists(target):
            raise FileExistsError(errno.EEXIST, "Destination exists", target)
        known = expected_sha256 if source == src else None
        files.append(
            _File(source, move_journal.parked_path(source), known or _identity(source), target)
        )
    # The claims outlive the rollback, which has to know what is ours.
    with (
        contextlib.ExitStack() as claims,
        _noted("move", files),
        _taken(files) as created,
    ):
        for file in files:
            created[file.dst] = _publish(file.parked, file.dst, claims)
        for file in files:
            # An editor that still had the file open may have written into either
            # name. Its work must not go away with the parked one.
            if not _holds(file.dst, file.identity) or not (
                _is_same_file(file.parked, file.dst) or _holds(file.parked, file.identity)
            ):
                raise OSError(errno.EBUSY, "File changed during move", file.src)


def remove_exact(path: str, expected_sha256: str) -> None:
    """Remove ``path`` only while it holds exactly these bytes; raises ``OSError`` otherwise."""
    file = _File(path, move_journal.parked_path(path), expected_sha256)
    with _noted("remove", [file]), _taken([file], must_go=True):
        pass


def _install(tmp_path: str, path: str, *, replace: bool, expected: str | None) -> None:
    """Give our private, finished ``tmp_path`` the name ``path``.

    ``expected`` is the identity of what may be replaced (see ``_File``).
    """
    if not replace:
        _publish(tmp_path, path)
        os.unlink(tmp_path)
        return
    if expected is None:
        os.replace(tmp_path, path)
        return
    if not expected.startswith(_LINK):
        require_content(path, expected)
    elif not _holds(path, expected):
        raise OSError(errno.EBUSY, "Link changed before replacing", path)
    installed = file_sha256(tmp_path)
    file = _File(path, move_journal.parked_path(path), expected)
    with _noted("replace", [file], new=tmp_path, new_sha256=installed), _taken([file]):
        try:
            created = _publish(tmp_path, path)
        except FileExistsError as exc:
            raise OSError(errno.EBUSY, "File changed during replacement", path) from exc
        if not _holds(path, installed):
            _take_back(tmp_path, path, created)
            raise OSError(errno.EBUSY, "File changed during replacement", path)
    with contextlib.suppress(OSError):  # swept later by its prefix
        os.unlink(tmp_path)


@contextlib.contextmanager
def _noted(kind: str, files: list[_File], **extra):
    recover_interrupted_moves()
    with move_journal.noted(kind, [asdict(f) for f in files], **extra):
        yield


@contextlib.contextmanager
def _taken(files: list[_File], *, must_go: bool = False):
    """Park ``files`` and check them; afterwards drop the parked names.

    Yields a dict for the names the block creates, with their stat. When it (or a
    check) fails, those are taken back and every parked file returns to its place.
    """
    parked: list[_File] = []
    created: dict[str, os.stat_result] = {}
    try:
        for file in files:
            os.rename(file.src, file.parked)
            parked.append(file)
            if not _is_expected(file):
                raise OSError(errno.EBUSY, "File contents changed", file.src)
        yield created
        if must_go:
            for file in files:
                os.unlink(file.parked)
    except BaseException:
        # All published names first: a crash in here must never look like a
        # finished move of only some of the files.
        for file in parked:
            if file.dst in created:
                _take_back(file.parked, file.dst, created[file.dst])
        for file in parked:
            if not _put_back(file.parked, file.src) and file is files[0]:
                break  # its metadata must not land beside another file: see _recover
        raise
    for file in files:
        try:
            os.unlink(file.parked)
        except FileNotFoundError:
            pass
        except OSError as exc:
            # The old name is free and the file is at its new one. The note stays,
            # so the hidden second copy is removed later.
            logger.warning("Could not remove %s yet: %s", file.parked, exc)


def _publish(source: str, dst: str, claims: contextlib.ExitStack | None = None) -> os.stat_result:
    """Create ``dst`` exclusively with the contents of ``source``, which stays.

    Fails when ``dst`` exists, also when it appeared a moment ago. ``claims`` keeps
    the note about a copy until the caller is done with ``source``. Returns the stat
    of the file that got the name.
    """
    ours = os.lstat(source)
    try:
        os.link(source, dst, follow_symlinks=False)
        return ours
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _NO_LINK_ERRNOS:
            raise
    with contextlib.ExitStack() as own:
        return _publish_copy(source, dst, claims if claims is not None else own)


def _publish_copy(source: str, dst: str, claims: contextlib.ExitStack) -> os.stat_result:
    """``_publish`` without hard links: finish the copy under a hidden name, then
    rename it. ``dst`` is never seen half written, and never replaced."""
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "Destination exists", dst)
    temp = os.path.join(os.path.dirname(dst), f"{_TEMP_PREFIX}{uuid.uuid4().hex}.tmp")
    try:
        created = _copy_to_new(
            source,
            temp,
            lambda st: claims.enter_context(move_journal.claimed(source, dst, st, temp)),
        )
        try:
            _rename_no_replace(temp, dst)
        except FileExistsError:
            raise
        except OSError as exc:
            logger.debug("No exclusive rename for %s: %s", dst, exc)
        else:
            move_journal.fsync_dir(os.path.dirname(dst))
            return created
    finally:
        with contextlib.suppress(OSError):  # gone already, or swept later by its prefix
            os.unlink(temp)
    return _copy_in_place(source, dst, claims)


def _copy_in_place(source: str, dst: str, claims: contextlib.ExitStack) -> os.stat_result:
    """The last resort: a share with neither hard links nor an exclusive rename."""
    claims.enter_context(move_journal.claimed(source, dst, None))
    created: list[os.stat_result] = []

    def claim(st: os.stat_result) -> None:
        created.append(st)
        claims.enter_context(move_journal.claimed(source, dst, st))

    try:
        _copy_to_new(source, dst, claim)
    except BaseException:
        if created:
            _take_back(source, dst, created[0], partial=True)
        raise
    move_journal.fsync_dir(os.path.dirname(dst))
    return created[0]


def _copy_to_new(source: str, path: str, claim: Callable[[os.stat_result], object]):
    """Copy into a file created exclusively; ``claim`` gets its stat before any content."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    with (
        open(os.open(source, flags), "rb") as reader,
        open(path, "xb") as writer,  # closing flushes, and can fail (disk full) as well
    ):
        created = os.fstat(writer.fileno())
        claim(created)
        shutil.copyfileobj(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())
    with contextlib.suppress(OSError):
        shutil.copystat(source, path, follow_symlinks=False)
    return created


def _take_back(source: str, dst: str, created: os.stat_result, *, partial: bool = False) -> None:
    """Remove ``dst``, which we created from ``source``, unless it was changed since."""
    try:
        _remove_ours(dst, source, _inode(created), partial=partial)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.error("Could not take back the copy at %s: %s", dst, exc)


def _remove_ours(path: str, source: str, inode: tuple[int, int], *, partial: bool = False) -> None:
    """Remove the file ``inode`` at ``path`` while it holds what ``source`` does.

    The identity is taken before the comparison and checked again once the file is
    parked, so a file saved here at any moment in between goes back to its place.
    """
    identity = _identity(path)
    if _inode(os.lstat(path)) != inode:
        return
    if not (_is_copy_of(path, source) if partial else _same_contents(path, source)):
        return
    file = _File(path, move_journal.parked_path(path), identity, inode=inode)
    with move_journal.noted("remove", [asdict(file)]), _taken([file]):
        pass  # the name must be free even if the share refuses the delete


def _is_same_file(a: str, b: str) -> bool:
    return os.path.samestat(os.lstat(a), os.lstat(b))


def _is_copy_of(path: str, source: str) -> bool:
    """``path`` is ``source`` itself (hard link), its copy or the start of one."""
    if _is_same_file(path, source):
        return True
    ours, theirs = regular_stat(path), regular_stat(source)
    if ours.st_size > theirs.st_size:
        return False
    with open(path, "rb") as a, open(source, "rb") as b:
        while chunk := a.read(1024 * 1024):
            if chunk != b.read(len(chunk)):
                return False
    return True


def _put_back(parked: str, src: str) -> bool:
    """Return a parked file to ``src``, never over a file saved there since.

    False when it is still parked; the note then stays for the next recovery.
    """
    if not os.path.lexists(parked):
        return True
    with contextlib.ExitStack() as claims:
        try:
            try:
                _rename_no_replace(parked, src)
                return True
            except FileExistsError:
                raise
            except OSError:
                _publish(parked, src, claims)
        except FileExistsError:
            if not _same_contents(src, parked):
                logger.error("%s was taken meanwhile, its file is kept at %s", src, parked)
                return False
        except OSError as exc:
            logger.error("Could not put %s back yet, it is kept at %s: %s", src, parked, exc)
            return False
        try:
            os.unlink(parked)
        except OSError as exc:
            logger.warning("Could not remove %s yet: %s", parked, exc)
        return True


# ── after a crash ────────────────────────────────────────────────────────────

_recovery = threading.Lock()
# A crash right after creating a name in place leaves an empty file that may be
# ours. It holds nothing, but if it is not, its writer may be about to fill it.
_EMPTY_IS_ABANDONED_S = 60


def recover_interrupted_moves() -> int:
    """Finish or take back every move a dead process left behind; returns how many.

    A move whose files all arrived is finished, any other one is taken back. A
    file whose place was taken meanwhile goes to the subtitle trash, where the
    user can see and restore it. Cheap when nothing is pending (one listing of a
    local folder). Never raises.
    """
    if not _recovery.acquire(blocking=False):
        return 0  # running already, or called by a move the recovery itself makes
    try:
        with move_journal.only_recovery() as alone:
            return _settle_notes() if alone else 0
    finally:
        _recovery.release()


def _settle_notes() -> int:
    settled = 0
    found = move_journal.interrupted()
    claims = [note for _path, note in found.copies]
    for path, note in sorted(found.moves, key=lambda item: not _moves_a_parked_file(item[1])):
        try:
            if _recover(note, claims, found.in_use):
                move_journal.forget(path)
                settled += 1
                found.parked.difference_update(f["parked"] for f in note["files"])
                continue
        except Exception as exc:  # noqa: BLE001 — one odd note must not block the rest
            logger.warning("Interrupted move not settled yet (%s): %s", path, exc)
        found.in_use.update(f["src"] for f in note["files"])
    for path, claim in found.copies:
        try:
            if _recover_copy(claim, found.parked):
                move_journal.forget(path)
        except Exception as exc:  # noqa: BLE001 — see above
            logger.warning("Interrupted copy not settled yet (%s): %s", path, exc)
    return settled


def _moves_a_parked_file(note: dict) -> bool:
    """A recovery that died itself: first bring the file back to its parked name."""
    return any(
        os.path.basename(f["src"]).startswith(move_journal.PARK_PREFIX) for f in note["files"]
    )


def _left_nothing(note: dict, files: list[_File]) -> bool:
    """Whether a move without parked files is over, not just out of sight.

    Its share may not be mounted yet; then the files look gone as well.
    """
    return (
        # The contents, not the name: another file can lie in the bare mount point.
        any(_holds(f.src, f.identity) for f in files)
        or all(f.dst is not None and _holds(f.dst, f.identity) for f in files)
        or move_journal.share_is_here(files[0].src, note.get("folder"), note["written_at"])
    )


def _recover(note: dict, claims: list[dict], in_use: set[str]) -> bool:
    """Settle one note; False while one of its files still waits under a parked name."""
    files = [
        _File(f["src"], f["parked"], f["identity"], f.get("dst"), f.get("inode"))
        for f in note["files"]
    ]
    if any(f.parked in in_use for f in files):
        return False  # another recovery is moving it
    waiting = [f for f in files if os.path.lexists(f.parked)]
    if not waiting:
        return _left_nothing(note, files)
    if _is_done(note, files, waiting):
        for file in waiting:
            os.unlink(file.parked)
        logger.info("Finished the interrupted %s of %s", note["kind"], waiting[0].src)
        return True
    for file in waiting:
        if file.dst is not None:
            _clear(file.dst, file.parked, claims)
        elif note.get("new"):
            _clear(file.src, note["new"], claims)
        if not _same_contents(file.src, file.parked):  # else it only misses the last delete
            _clear(file.src, file.parked, claims)
    for file in waiting:
        if _put_back(file.parked, file.src):
            logger.warning("Took back the interrupted %s of %s", note["kind"], file.src)
        elif os.path.lexists(file.src):
            _rescue(file, files[1:] if file is files[0] else [])
            break
        else:
            break  # no space for it yet
    return not any(os.path.lexists(f.parked) for f in files)


def _recover_copy(claim: dict, parked: set[str]) -> bool:
    """Settle a copy that belongs to no move (any more); False while it still may.

    ``parked`` are the names that unsettled moves wait for.
    """
    source, dst, temp = claim["source"], claim["dst"], claim.get("temp")
    if temp:  # a name only we ever used
        with contextlib.suppress(FileNotFoundError, NotADirectoryError):
            os.unlink(temp)
    if move_journal.has_parked_name(source):
        return source not in parked
    if not os.path.lexists(source):
        return _is_claimed(dst, claim) or move_journal.share_is_here(
            source, claim.get("folder"), claim["written_at"]
        )
    if not temp and not _same_contents(dst, source):
        _clear(dst, source, [claim])
    return True


def _is_claimed(path: str, claim: dict) -> bool:
    try:
        return list(_inode(os.lstat(path))) == claim["file"]
    except OSError:
        return False


def _clear(path: str, source: str, claims: list[dict]) -> None:
    """Free ``path`` of what the dead process made of ``source`` there; anything else stays.

    Raises ``OSError`` while that cannot be told or done, so the note is kept.
    """
    try:
        st = regular_stat(path)
    except OSError:
        return  # nothing there, or a link: never ours
    if not os.path.lexists(source):
        return
    if _is_same_file(path, source):
        _remove_ours(path, source, _inode(st))
        return
    mine = [c for c in claims if c["dst"] == path and c["source"] == source]
    if list(_inode(st)) in [c["file"] for c in mine]:
        _remove_ours(path, source, _inode(st), partial=True)
        return
    in_place = [c for c in mine if not c.get("temp")]
    if not in_place:
        return
    if st.st_size == 0:
        if abs(time.time() - st.st_mtime) < _EMPTY_IS_ABANDONED_S:
            raise OSError(errno.EAGAIN, "Empty file may still be written", path)
        _remove_ours(path, source, _inode(st), partial=True)
    elif any(c["file"] for c in in_place) and _is_start_of(path, source):
        # We created a file here, but the share numbers its files anew after a
        # remount: no proof against one saved since, so it stays recoverable.
        _rescue(_File(path, path, ""), [])


def _is_done(note: dict, files: list[_File], waiting: list[_File]) -> bool:
    """Whether only the parked names are left to delete; completes a move that can be."""
    if note["kind"] == "move":
        return _arrived(files, waiting)
    if note["kind"] == "replace":
        return all(
            _holds(f.src, str(note.get("new_sha256"))) and _holds(f.parked, f.identity)
            for f in waiting
        )
    return all(_is_expected(f) for f in waiting)  # checked, only the delete is left


def _arrived(files: list[_File], waiting: list[_File]) -> bool:
    """Whether every file of a move is at its target.

    When some are and the other targets are free, those get theirs now: the files
    that arrived need not be taken back then, which takes a proof they are ours.
    """
    if any(f.dst is None for f in waiting):
        return False
    here = [f for f in waiting if _same_contents(f.parked, f.dst)]
    if _was_rewritten(files[0], here):
        _drop_old_scores(files[0], here)
        return True  # without the scores: they describe lines that are gone
    missing = [f for f in waiting if f not in here]
    never_taken = any(
        f not in waiting and _holds(f.src, f.identity) and not _holds(f.dst or "", f.identity)
        for f in files
    )
    if not here or never_taken or any(os.path.lexists(f.dst) for f in missing):
        return False
    created = []
    try:
        for file in missing:
            created.append((file, _publish(file.parked, file.dst)))
        if all(_holds(f.dst, f.identity) for f in here):
            return True
        logger.warning("%s was replaced while its move was being completed", here[0].dst)
    except OSError as exc:
        logger.warning("Could not complete the move to %s: %s", missing[0].dst, exc)
    for file, st in created:  # the scores describe the parked lines, not the new ones
        _take_back(file.parked, file.dst, st)
    if not _was_rewritten(files[0], here):
        return False
    _drop_old_scores(files[0], here)
    return True


def _drop_old_scores(main: _File, here: list[_File]) -> None:
    """Remove the metadata that arrived with lines overwritten since.

    Only ours with its old contents; scores saved for the new lines stay.
    """
    for file in here:
        if file is not main and _is_same_file(file.parked, file.dst):
            if _holds(file.dst, file.identity):
                _remove_ours(file.dst, file.parked, _inode(os.lstat(file.dst)))


def _was_rewritten(main: _File, here: list[_File]) -> bool:
    """Whether another program wrote into the moved file at its target.

    As a hard link it changed the parked one too, so the two still look equal.
    """
    try:
        return (
            main in here
            and _is_same_file(main.parked, main.dst)
            and not _holds(main.dst, main.identity)
        )
    except OSError:
        return False


def _is_start_of(path: str, source: str) -> bool:
    try:
        return _is_copy_of(path, source) and not _same_contents(path, source)
    except OSError:
        return False


def _same_contents(a: str, b: str) -> bool:
    try:
        return _is_copy_of(a, b) and _is_copy_of(b, a)
    except OSError:
        return False


def _rescue(file: _File, metadata: list[_File]) -> None:
    """Make a file whose place was taken reachable in the trash, its metadata with it."""
    from services.sidecar_trash import rescue_parked

    beside = []
    for extra in metadata:
        if os.path.lexists(extra.parked):
            beside.append((extra.parked, extra.src))
        elif _holds(extra.src, extra.identity):  # the crash came before it was taken
            beside.append((extra.src, extra.src))
    rescue_parked(file.parked, file.src, beside)
