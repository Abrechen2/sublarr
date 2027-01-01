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
exclusively. Whatever does not match goes back untouched. ``move_no_replace``,
``remove_exact`` and every ``expected_sha256`` write work this way, and
``utils.move_journal`` notes each of them first, so a crash in between is
finished or taken back by ``recover_interrupted_moves``.

Taking back removes only a file we know we created: this call did, it is a hard
link of the parked one, or the journal holds our claim on it. What merely looks
like our copy, or like the start of it, belongs to somebody else and stays.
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
            _publish(file.parked, file.dst, claims)
            created.add(file.dst)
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
            _publish(tmp_path, path)
        except FileExistsError as exc:
            raise OSError(errno.EBUSY, "File changed during replacement", path) from exc
        if not _holds(path, installed):
            _take_back(tmp_path, path)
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

    Yields a set for the names the block creates. When it (or a check) fails,
    those are taken back and every parked file returns to its place.
    """
    parked: list[_File] = []
    created: set[str] = set()
    try:
        for file in files:
            os.rename(file.src, file.parked)
            parked.append(file)
            if not _holds(file.parked, file.identity):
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
                _take_back(file.parked, file.dst)
        for file in parked:
            _put_back(file.parked, file.src)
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


def _publish(source: str, dst: str, claims: contextlib.ExitStack | None = None) -> None:
    """Create ``dst`` exclusively with the contents of ``source``, which stays.

    A hard link, or an exclusive create where the share cannot link: both fail
    when ``dst`` exists, also when it appeared a moment ago. ``claims`` keeps the
    note about a copy until the caller is done with ``source``.
    """
    try:
        os.link(source, dst, follow_symlinks=False)
        return
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _NO_LINK_ERRNOS:
            raise
    with contextlib.ExitStack() as own:
        _copy_exclusively(source, dst, claims if claims is not None else own)


def _copy_exclusively(source: str, dst: str, claims: contextlib.ExitStack) -> None:
    with open(os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as reader:
        writer = open(dst, "xb")  # noqa: SIM115 — closed inside the cleanup scope
        created = os.fstat(writer.fileno())
        try:
            with writer:  # closing flushes, and can fail (disk full) as well
                claims.enter_context(move_journal.claimed(source, dst, created))
                shutil.copyfileobj(reader, writer)
                writer.flush()
                os.fsync(writer.fileno())
        except BaseException:
            _take_back_partial(source, dst, created)
            raise
    with contextlib.suppress(OSError):
        shutil.copystat(source, dst, follow_symlinks=False)
    move_journal.fsync_dir(os.path.dirname(dst))


def _take_back(source: str, dst: str) -> None:
    """Remove ``dst``, which we created from ``source``, unless it was changed since."""
    try:
        if os.path.lexists(dst) and _same_contents(dst, source):
            _remove_ours(dst)
    except OSError as exc:
        logger.error("Could not take back the copy at %s: %s", dst, exc)


def _take_back_partial(source: str, dst: str, created: os.stat_result) -> None:
    """Remove the copy that just failed, unless the name leads to another file now."""
    try:
        if os.path.samestat(os.lstat(dst), created) and _is_copy_of(dst, source):
            _remove_ours(dst)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.error("Could not take back the copy at %s: %s", dst, exc)


def _remove_ours(path: str) -> None:
    """Remove a file known to be ours; one that is saved there meanwhile stays."""
    file = _File(path, move_journal.parked_path(path), _identity(path))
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
    """Return a parked file to ``src``, never over a file saved there since."""
    if not os.path.lexists(parked):
        return True
    with contextlib.ExitStack() as claims:
        try:
            _publish(parked, src, claims)
        except FileExistsError:
            pass
        except OSError as exc:
            logger.debug("Could not publish %s at %s: %s", parked, src, exc)
            return _claim_and_rename(parked, src, claims)
        if not _same_contents(src, parked):
            logger.error("%s was taken meanwhile, its previous file is kept at %s", src, parked)
            return False
        try:
            os.unlink(parked)
        except OSError as exc:
            logger.warning("Could not remove %s yet: %s", parked, exc)
        return True


def _claim_and_rename(parked: str, src: str, claims: contextlib.ExitStack) -> bool:
    """Put back where neither a hard link nor a second copy is possible (disk full):
    claim the name with an empty file, then rename over that one."""
    try:
        fd = os.open(src, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            created = os.fstat(fd)
        finally:
            os.close(fd)
    except OSError as exc:
        logger.error("Could not put %s back, it is kept at %s: %s", src, parked, exc)
        return False
    try:
        # Without the note the recovery still knows an old empty file holds nothing.
        with contextlib.suppress(OSError):
            claims.enter_context(move_journal.claimed(parked, src, created))
        if os.lstat(src).st_size == 0:
            os.replace(parked, src)
            return True
    except OSError as exc:
        logger.error("Could not put %s back, it is kept at %s: %s", src, parked, exc)
        with contextlib.suppress(OSError):
            if os.lstat(src).st_size == 0:
                os.unlink(src)
    return False


# ── after a crash ────────────────────────────────────────────────────────────

_recovery = threading.Lock()
# A crash between creating a name and noting it leaves an empty file nobody can
# prove to be ours. It holds nothing, but its writer may be about to fill it.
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
    moves, copies = move_journal.interrupted()
    claims = [note for _path, note in copies]
    for path, note in moves:
        try:
            if _recover(note, claims):
                move_journal.forget(path)
                settled += 1
        except Exception as exc:  # noqa: BLE001 — one odd note must not block the rest
            logger.warning("Interrupted move not settled yet (%s): %s", path, exc)
    for path, claim in copies:
        try:
            if _recover_copy(claim):
                move_journal.forget(path)
        except Exception as exc:  # noqa: BLE001 — see above
            logger.warning("Interrupted copy not settled yet (%s): %s", path, exc)
    return settled


def _recover(note: dict, claims: list[dict]) -> bool:
    """Settle one note; False while one of its files still waits under a parked name."""
    files = [_File(f["src"], f["parked"], f["identity"], f.get("dst")) for f in note["files"]]
    folders = {os.path.dirname(p) for f in files for p in (f.parked, f.dst) if p}
    if not all(os.path.isdir(folder) for folder in folders):
        return False  # the share is not mounted right now
    waiting = [f for f in files if os.path.lexists(f.parked)]
    if not waiting:
        return True
    if _is_done(note, waiting):
        for file in waiting:
            os.unlink(file.parked)
        logger.info("Finished the interrupted %s of %s", note["kind"], waiting[0].src)
        return True
    for file in waiting:
        if file.dst is not None:
            _clear(file.dst, file.parked, claims)
        elif note.get("new"):
            _clear(file.src, note["new"], claims)
    for file in waiting:
        if not _same_contents(file.src, file.parked):  # else it only misses the last delete
            _clear(file.src, file.parked, claims)
        if _put_back(file.parked, file.src):
            logger.warning("Took back the interrupted %s of %s", note["kind"], file.src)
        elif os.path.lexists(file.parked):
            _rescue(file)
    return not any(os.path.lexists(f.parked) for f in files)


def _recover_copy(claim: dict) -> bool:
    """Settle a copy that belongs to no move (any more); False while it still may."""
    source, dst = claim["source"], claim["dst"]
    if not all(os.path.isdir(os.path.dirname(p)) for p in (source, dst)):
        return False
    if move_journal.is_parked(source):
        return False  # its move is not settled
    if os.path.lexists(source) and not _same_contents(dst, source):
        _clear(dst, source, [claim])
    return True


def _clear(path: str, source: str, claims: list[dict]) -> None:
    """Free ``path`` of what the dead process made of ``source`` there; anything else stays.

    Raises ``OSError`` while that cannot be told or done, so the note is kept.
    """
    try:
        st = regular_stat(path)
    except OSError:
        return  # nothing there, or a link: never ours
    if os.path.lexists(source) and _is_same_file(path, source):
        _remove_ours(path)
        return
    mine = [c["file"] for c in claims if c["dst"] == path and c["source"] == source]
    if mine and os.path.lexists(source) and _is_copy_of(path, source):
        if [st.st_dev, st.st_ino] in mine or _same_contents(path, source):
            _remove_ours(path)
        else:
            # Created by us, but the share numbers its files anew after a remount:
            # no proof against a file saved there since, so it stays recoverable.
            _rescue(_File(path, path, ""))
    elif st.st_size == 0:
        if abs(time.time() - st.st_mtime) < _EMPTY_IS_ABANDONED_S:
            raise OSError(errno.EAGAIN, "Empty file may still be written", path)
        _remove_ours(path)


def _is_done(note: dict, waiting: list[_File]) -> bool:
    if note["kind"] == "move":
        return all(f.dst is not None and _same_contents(f.parked, f.dst) for f in waiting)
    if note["kind"] == "replace":
        return all(
            _holds(f.src, str(note.get("new_sha256"))) and _holds(f.parked, f.identity)
            for f in waiting
        )
    return all(_holds(f.parked, f.identity) for f in waiting)  # checked, only the delete is left


def _same_contents(a: str, b: str) -> bool:
    try:
        return _is_copy_of(a, b) and _is_copy_of(b, a)
    except OSError:
        return False


def _rescue(file: _File) -> None:
    from services.sidecar_trash import rescue_parked

    rescue_parked(file.parked, file.src)
