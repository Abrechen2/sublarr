"""Durable notes about files that are between two names.

``utils.atomic_write`` takes a file out of its place before it acts on it: it
renames the file to a hidden name in the same folder (``PARK_PREFIX``), checks
those bytes and only then publishes or removes them. A process that dies in
between leaves the file under the hidden name. The note written here *before*
that rename says where the file belongs, so the next run can finish the move or
take it back (``atomic_write.recover_interrupted_moves``).

One small JSON file per move, in ``<config_dir>/moves``: local and persistent,
while the library can be a share that is slow to walk. A note that cannot be
written stops the move, the file is then still in its place.

Where the share cannot link, a new name is made by copying. ``claimed`` notes
which file we created for that, with its inode: only that note makes the file
ours. Equal contents never do, another program may have saved them.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import socket
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache

try:
    import fcntl
except ImportError:  # Windows: one process, the lock inside it is enough
    fcntl = None

logger = logging.getLogger(__name__)

#: Hidden name of a file that is being moved. Not the ``.sublarr-`` prefix of
#: the write temps: those are deleted by age, a parked file can be the only copy.
PARK_PREFIX = ".sublarr_parked_"

_NOTE_SUFFIX = ".json"
_COPY = "copy"
# A file seen neither at its old nor at its new place may be on a share that is not
# mounted. After this long it is taken to be gone.
_MISSING_GRACE_S = 30 * 24 * 60 * 60
# Another container sharing the library cannot be asked whether it still runs.
_FOREIGN_HOST_GRACE_S = 10 * 60

_active_lock = threading.Lock()
_active: set[str] = set()


def parked_path(path: str) -> str:
    """A fresh hidden name beside ``path`` (same folder, so a rename reaches it)."""
    return os.path.join(os.path.dirname(path), PARK_PREFIX + uuid.uuid4().hex)


def fsync_dir(directory: str) -> None:
    """Make new names in ``directory`` survive a power loss, where the share can."""
    with contextlib.suppress(OSError):
        fd = os.open(directory or ".", os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def folder_inode(path: str) -> int | None:
    """Inode of the folder ``path`` is in: tells a share from its bare mount point."""
    try:
        return os.stat(os.path.dirname(path) or ".").st_ino
    except OSError:
        return None


def share_is_here(path: str, noted_inode: object, noted_at: float) -> bool:
    """Whether a file missing at ``path`` is really gone, not on an unmounted share.

    A bare mount point looks like the folder without its files. ``noted_inode`` is
    what ``folder_inode`` said when they were there. Some shares number their folders
    anew, then only time decides.
    """
    inode = folder_inode(path)
    if inode is None:
        return False
    return inode == noted_inode or time.time() - noted_at > _MISSING_GRACE_S


def _journal_dir() -> str:
    """``<config_dir>/moves``; only without a config folder (tests, a plain script)
    the folder of the database or the temp folder takes its place."""
    bases: list[str] = []
    try:
        from config import get_settings

        settings = get_settings()
        bases = [
            base
            for base in (
                getattr(settings, "config_dir", ""),
                os.path.dirname(str(getattr(settings, "db_path", "") or "")),
            )
            if isinstance(base, str) and base
        ]
    except Exception as exc:  # noqa: BLE001 — a script without settings still needs notes
        logger.debug("move journal: no settings: %s", exc)
    base = next((b for b in bases if os.path.isdir(b)), None) or tempfile.gettempdir()
    return os.path.join(base, "moves")


# ── who wrote a note, and is it still running ────────────────────────────────


def _started_at(pid: int) -> str:
    """Kernel start time of ``pid`` (a pid alone is reused after a restart), or ''."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as fh:
            return fh.read().rpartition(")")[2].split()[19]
    except (OSError, IndexError):
        return ""


@lru_cache(maxsize=4)
def _owner_of(pid: int) -> dict:
    return {"host": socket.gethostname(), "pid": pid, "started": _started_at(pid)}


def current_owner() -> dict:
    return dict(_owner_of(os.getpid()))


def owner_is_gone(owner: object, written_at: float) -> bool:
    """Whether the process that wrote a note at ``written_at`` can no longer finish it."""
    if not isinstance(owner, dict):
        return True
    mine = current_owner()
    if owner.get("host") == mine["host"] and mine["started"]:
        try:
            return _started_at(int(owner["pid"])) != owner.get("started")
        except (KeyError, TypeError, ValueError):
            return True
    return time.time() - written_at > _FOREIGN_HOST_GRACE_S


# ── notes ────────────────────────────────────────────────────────────────────


@contextmanager
def noted(kind: str, files: list[dict], **extra) -> Iterator[None]:
    """Keep a durable note of ``files`` while the block moves them.

    The note goes away with the block, unless a parked file is still there: then
    it stays and the next recovery deals with it. Raises ``OSError`` before the
    block runs when the note cannot be written.
    """
    note = {
        "kind": kind,
        "owner": current_owner(),
        "files": files,
        "folder": folder_inode(files[0]["src"]),
        **extra,
    }
    with _kept_while(note, lambda: any(os.path.lexists(f["parked"]) for f in files)):
        yield


def claimed(source: str, dst: str, created: os.stat_result | None, temp: str | None = None):
    """Note the file we created as the copy of ``source`` for ``dst``.

    It is at ``temp`` until it gets its name. ``created`` None: we are about to
    create ``dst`` itself. Stays behind only while a parked ``source`` does: until
    then the recovery may have to know that ``dst`` is ours.
    """
    note = {
        "kind": _COPY,
        "owner": current_owner(),
        "source": source,
        "dst": dst,
        "file": [created.st_dev, created.st_ino] if created is not None else [],
        "temp": temp,
        "folder": folder_inode(source),
    }
    return _kept_while(note, lambda: is_parked(source))


def has_parked_name(path: str) -> bool:
    return os.path.basename(path).startswith(PARK_PREFIX)


def is_parked(path: str) -> bool:
    return has_parked_name(path) and os.path.lexists(path)


@contextmanager
def _kept_while(note: dict, unfinished: Callable[[], bool]) -> Iterator[None]:
    """Write ``note`` for the block; afterwards drop it unless ``unfinished()``."""
    note_id = uuid.uuid4().hex
    directory = _journal_dir()
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, note_id + _NOTE_SUFFIX)
    with _active_lock:
        _active.add(note_id)
    try:
        _write(path, note)
        try:
            yield
        finally:
            if not unfinished():
                forget(path)
    finally:
        with _active_lock:
            _active.discard(note_id)


def _write(path: str, note: dict) -> None:
    try:
        with open(path, "x", encoding="utf-8") as fh:
            json.dump(note, fh)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        forget(path)
        raise
    fsync_dir(os.path.dirname(path))


def forget(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        # Harmless: a note whose files are all in place is dropped later.
        logger.warning("move journal: could not remove %s: %s", path, exc)


@contextmanager
def only_recovery() -> Iterator[bool]:
    """False while another process (the worker container) settles the same notes."""
    fd = None
    try:
        if fcntl is not None:
            with contextlib.suppress(OSError):
                fd = os.open(_journal_dir(), os.O_RDONLY)
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            except OSError as exc:  # a config folder on a share without locks
                logger.debug("move journal: no lock: %s", exc)
        yield True
    finally:
        if fd is not None:
            os.close(fd)


@dataclass
class Leftovers:
    """``(note path, note)`` of what nobody works on any more."""

    moves: list[tuple[str, dict]] = field(default_factory=list)
    copies: list[tuple[str, dict]] = field(default_factory=list)
    #: Files that moves still running (or not yet known to be dead) took away.
    in_use: set[str] = field(default_factory=set)
    #: Hidden names a note still waits for.
    parked: set[str] = field(default_factory=set)


def interrupted() -> Leftovers:
    directory = _journal_dir()
    try:
        names = sorted(n for n in os.listdir(directory) if n.endswith(_NOTE_SUFFIX))
    except OSError:
        return Leftovers()
    found = Leftovers()
    for name in names:
        with _active_lock:
            running = name.removesuffix(_NOTE_SUFFIX) in _active
        path = os.path.join(directory, name)
        try:
            written_at = os.stat(path).st_mtime
            with open(path, encoding="utf-8") as fh:
                note = json.load(fh)
        except FileNotFoundError:
            continue  # finished since the listing
        except (OSError, ValueError) as exc:
            # Torn while it was written: its move never started.
            logger.warning("move journal: unreadable note %s: %s", path, exc)
            if isinstance(exc, ValueError) and time.time() - written_at > _FOREIGN_HOST_GRACE_S:
                forget(path)
            continue
        if not _valid(note):
            logger.warning("move journal: ignoring malformed note %s", path)
            continue
        owner = note.get("owner")
        note["written_at"] = written_at
        if note["kind"] != _COPY:
            found.parked.update(f["parked"] for f in note["files"])
        if not running and (owner == current_owner() or owner_is_gone(owner, written_at)):
            (found.copies if note["kind"] == _COPY else found.moves).append((path, note))
        elif note["kind"] != _COPY:
            found.in_use.update(f["src"] for f in note["files"])
    return found


def _valid(note: object) -> bool:
    if not isinstance(note, dict) or not isinstance(note.get("kind"), str):
        return False
    if note["kind"] == _COPY:
        return isinstance(note.get("file"), list) and all(
            isinstance(note.get(k), str) for k in ("source", "dst")
        )
    files = note.get("files")
    return (
        isinstance(files, list)
        and bool(files)
        and all(
            isinstance(f, dict)
            and all(isinstance(f.get(k), str) for k in ("src", "parked", "identity"))
            and os.path.basename(f["parked"]).startswith(PARK_PREFIX)
            and os.path.dirname(f["parked"]) == os.path.dirname(f["src"])
            for f in files
        )
    )
