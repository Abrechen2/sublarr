"""Boot-time database guardrails.

Two cheap checks that run on every start and are surfaced in the health payload
(``database`` block) and the UI:

* ``PRAGMA quick_check`` on SQLite (skipped on PostgreSQL), so corruption shows
  up loudly instead of as a mysterious failure later.
* Whether the data directory sits on a persistent mount. A container without a
  volume on ``/config`` starts from an empty database after every recreate.

Both are diagnostics only. "Cannot tell" is a legitimate answer for the volume
check and is never reported as a failure.
"""

import logging
import os
import sqlite3
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

_MOUNTINFO_PATH = "/proc/self/mountinfo"
# Filesystems a container runtime uses for its throw-away root layer.
_EPHEMERAL_ROOT_FSTYPES = frozenset({"overlay", "aufs"})
# A dedicated mount of one of these is gone with the container, too (--tmpfs /config).
_VOLATILE_FSTYPES = frozenset({"tmpfs", "ramfs"})
_QUICK_CHECK_MAX_LINES = 5

_state: dict = {}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def active_sqlite_path(engine_url, fallback: str) -> str:
    """The SQLite file the engine really uses, else ``fallback`` (``db_path``).

    ``database_url`` can name another file than ``db_path``; checking the unused one
    would report "ok" for a database nobody reads.
    """
    database = getattr(engine_url, "database", None)
    if database and database != ":memory:":
        return str(database)
    return fallback


def run_quick_check(db_path: str, timeout: float = 10) -> dict:
    """Run ``PRAGMA quick_check`` on a SQLite file without ever creating it."""
    result = {"status": "error", "message": "", "checked_at": _now()}
    if not db_path or not os.path.isfile(db_path):
        result["message"] = "database file not found"
        return result
    try:
        conn = sqlite3.connect(db_path, timeout=timeout)
        try:
            rows = conn.execute("PRAGMA quick_check").fetchall()
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        # Locked, busy, cannot open: the file may be perfectly fine. A subclass of
        # DatabaseError, so it has to be caught first.
        result["message"] = str(exc)
        return result
    except sqlite3.DatabaseError as exc:
        # "file is not a database" / "malformed" — the file itself is damaged.
        result.update(status="failed", message=str(exc))
        return result
    except sqlite3.Error as exc:
        result["message"] = str(exc)
        return result
    lines = [str(r[0]) for r in rows]
    if lines == ["ok"]:
        result.update(status="ok", message="ok")
    else:
        result.update(status="failed", message="; ".join(lines[:_QUICK_CHECK_MAX_LINES]))
    return result


def _read_mountinfo() -> str | None:
    try:
        with open(_MOUNTINFO_PATH, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def _in_container() -> bool:
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


def _unescape(mount_point: str) -> str:
    # mountinfo octal-escapes space, tab, newline and backslash.
    for esc, ch in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
        mount_point = mount_point.replace(esc, ch)
    return mount_point


def _parse_mounts(text: str) -> list[tuple[str, str]]:
    """Return ``(mount_point, fstype)`` pairs from mountinfo text."""
    mounts = []
    for line in text.splitlines():
        parts = line.split()
        if "-" not in parts:
            continue
        sep = parts.index("-")
        if sep < 5 or len(parts) <= sep + 1:
            continue
        mounts.append((_unescape(parts[4]), parts[sep + 1]))
    return mounts


def check_persistent_volume(
    data_dir: str, mountinfo: str | None = ..., in_container: bool | None = None
) -> dict:
    """Is ``data_dir`` on a persistent mount? ``persistent`` is True/False/None.

    None means "cannot tell" (not a container, unreadable or unusual mount
    table) and must not be presented as a problem.
    """
    if in_container is None:
        in_container = _in_container()
    if mountinfo is ...:
        mountinfo = _read_mountinfo()
    if not in_container:
        return {"persistent": None, "reason": "not_container"}
    if not mountinfo:
        return {"persistent": None, "reason": "mountinfo_unreadable"}

    target = os.path.normpath(data_dir) if data_dir else ""
    best: tuple[str, str] | None = None
    for mount_point, fstype in _parse_mounts(mountinfo):
        mp = os.path.normpath(mount_point)
        covers = mp == "/" or target == mp or target.startswith(mp.rstrip("/") + "/")
        if covers and (best is None or len(mp) > len(best[0])):
            best = (mp, fstype)
    if best is None:
        return {"persistent": None, "reason": "no_matching_mount"}
    mount_point, fstype = best
    if mount_point != "/":
        if fstype in _VOLATILE_FSTYPES:
            return {"persistent": False, "reason": "volatile_mount", "mount_point": mount_point}
        return {"persistent": True, "reason": "dedicated_mount", "mount_point": mount_point}
    if fstype in _EPHEMERAL_ROOT_FSTYPES:
        return {"persistent": False, "reason": "container_root_layer"}
    return {"persistent": None, "reason": "root_filesystem"}


def run_boot_checks(db_path: str, data_dir: str, postgres: bool) -> dict:
    """Run both checks once and remember the result for the health payload."""
    if postgres:
        quick = {"status": "skipped", "message": "PostgreSQL", "checked_at": _now()}
    else:
        quick = run_quick_check(db_path)
        if quick["status"] == "failed":
            logger.error(
                "Database quick_check FAILED (%s). Back up the file now, before anything "
                "else writes to it.",
                quick["message"],
            )
    if postgres:
        # The database lives on a server; the local data dir says nothing about it.
        volume = {"persistent": None, "reason": "postgresql"}
    else:
        volume = check_persistent_volume(data_dir)
    if volume["persistent"] is False:
        logger.error(
            "The data directory %s is not on a persistent volume: the database is lost "
            "when the container is recreated. Mount a volume on it.",
            data_dir,
        )
    _state.clear()
    _state.update(
        backend="postgresql" if postgres else "sqlite",
        quick_check=quick,
        persistent_volume=volume,
    )
    return get_database_block()


def get_database_block() -> dict:
    """The additive ``database`` block of the health payload."""
    if not _state:
        return {
            "backend": None,
            "quick_check": {"status": "unknown", "message": "", "checked_at": None},
            "persistent_volume": {"persistent": None, "reason": "not_checked"},
            "needs_attention": False,
        }
    block = dict(_state)
    block["needs_attention"] = (
        block["quick_check"]["status"] == "failed"
        or block["persistent_volume"]["persistent"] is False
    )
    return block
