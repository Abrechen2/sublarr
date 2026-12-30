"""Cross-process admission for database replacement.

An idle worker holds nothing. Every active unit of work holds a shared lock
until it has finished, including the gaps between commits. The exclusive
try-lock is therefore also the acknowledgement from all writers. No registry
of PIDs, heartbeat expiry or maintenance row in the database being replaced.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

from flask import Flask, current_app, g, has_app_context, jsonify, request
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError

from error_handler import SublarrError

logger = logging.getLogger(__name__)
_KEY = 0x53554252  # SUBR, distinct from the migration advisory lock
_EXTENSION = "restore_pause"
#: How long a restore waits for requests that are already being served.
DRAIN_TIMEOUT_S = 10.0
_DRAIN_POLL_S = 0.1


class PauseError(SublarrError):
    """Admission was refused or could not be verified."""


class RestoreGate:
    def __init__(self, engine: Engine) -> None:
        self.path = engine.url.database
        self.locks: Engine | None = None
        self._reset_users()
        if engine.dialect.name == "postgresql":
            # Never borrow a second connection from the application pool:
            # concurrent requests could exhaust it waiting for each other.
            # Session locks span commits without an idle transaction.
            self.locks = create_engine(
                engine.url,
                isolation_level="AUTOCOMMIT",
                pool_pre_ping=True,
                pool_size=1,
                max_overflow=0,
                pool_timeout=5,
                connect_args={"connect_timeout": 5},
            )
        event.listen(engine, "begin", self.check_transaction)

    def _reset_users(self) -> None:
        self._mutex = threading.Lock()
        self._active = ExitStack()
        self._users = 0
        self._exclusive = False
        #: A restore is waiting; new web requests are turned away meanwhile.
        self.draining = False

    def after_fork(self) -> None:
        # A work horse must neither inherit admission nor close parent sockets.
        # Do not let finalization of an inherited generator unlock a live
        # parent session. RQ exits the forked child with os._exit().
        self._inherited = self._active
        self._reset_users()
        if self.locks is not None:
            self.locks.dispose(close=False)

    @contextmanager
    def hold(self, *, exclusive: bool = False) -> Iterator[Connection | None]:
        """One lock connection per process, even with many simultaneous ticks."""
        conn = None
        with self._mutex:
            if self._exclusive or (exclusive and self._users):
                raise PauseError("Restore lock busy")
            if not self._users:
                conn = self._active.enter_context(self._lock(exclusive))
            self._users += 1
            self._exclusive = exclusive
        try:
            yield conn
        finally:
            with self._mutex:
                self._users -= 1
                if not self._users:
                    self._exclusive = False
                    self._active.close()

    @contextmanager
    def drained(self, timeout: float) -> Iterator[Connection | None]:
        """Take the exclusive lock once the work already running has finished.

        New web requests are refused meanwhile (``draining``), so a busy UI
        cannot keep the restore out. Contexts opened by the work being waited
        for must still get in. Polling, not a blocking database lock: a queued
        exclusive waiter would refuse that work's next transaction.
        """
        with self._mutex:
            if self.draining or self._exclusive:
                raise PauseError("Restore lock busy")
            self.draining = True
        deadline = time.monotonic() + timeout
        try:
            with ExitStack() as stack:
                while True:
                    try:
                        conn = stack.enter_context(self.hold(exclusive=True))
                        break
                    except PauseError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(_DRAIN_POLL_S)
                yield conn
        finally:
            self.draining = False

    @contextmanager
    def _lock(self, exclusive: bool) -> Iterator[Connection | None]:
        if self.locks is None:
            if not self.path or self.path == ":memory:" or os.name != "posix":
                yield None
                return
            import fcntl

            # A stable sibling survives replacement of the SQLite file.
            with open(self.path + ".restore.lock", "a") as handle:
                mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                try:
                    fcntl.flock(handle, mode | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise PauseError("Restore lock busy") from exc
                yield None
            return

        with self.locks.connect() as conn:
            lock = (
                "SELECT pg_try_advisory_lock(:key)"
                if exclusive
                else "SELECT pg_try_advisory_lock_shared(:key)"
            )
            unlock = (
                "SELECT pg_advisory_unlock(:key)"
                if exclusive
                else "SELECT pg_advisory_unlock_shared(:key)"
            )
            try:
                acquired = conn.scalar(text(lock), {"key": _KEY})
            except BaseException:
                conn.invalidate()
                raise
            if not acquired:
                raise PauseError("Restore lock busy")
            try:
                yield conn
            finally:
                # A session lock must never be returned to the pool.
                try:
                    conn.scalar(text(unlock), {"key": _KEY})
                except BaseException:
                    conn.invalidate()
                    raise

    def check_transaction(self, conn: Connection) -> None:
        """Cover ad-hoc background contexts and direct engine users as well."""
        if has_app_context():
            if g.get("_restoring"):
                return
            admit_work()
        if self.locks is not None and not conn.scalar(
            text("SELECT pg_try_advisory_xact_lock_shared(:key)"), {"key": _KEY}
        ):
            raise PauseError("Restore in progress")


def admit_work(*, wait: bool = False) -> None:
    """Hold admission for this app context, including worker job callbacks."""
    if not has_app_context():
        return
    gate = current_app.extensions.get(_EXTENSION)
    if gate is None or g.get("_restore_work") or g.get("_restoring"):
        return
    stack = ExitStack()
    while True:
        try:
            stack.enter_context(gate.hold())
            break
        except PauseError:
            if not wait:
                raise
            time.sleep(0.25)
    g._restore_work = stack


def _release_work(error: BaseException | None = None) -> None:
    if stack := g.pop("_restore_work", None):
        stack.close()


@contextmanager
def exclusive_pause() -> Iterator[None]:
    """Upgrade the restore request only after discarding its old session."""
    from extensions import db

    if not has_app_context():
        # Process-only guard users without a database (e.g. diagnostic tests).
        yield
        return
    gate: RestoreGate = current_app.extensions[_EXTENSION]
    db.session.remove()
    _release_work()
    with ExitStack() as stack:
        try:
            conn = stack.enter_context(gate.drained(DRAIN_TIMEOUT_S))
        except (OSError, SQLAlchemyError) as exc:
            raise PauseError("Could not verify the pause") from exc
        g._restoring = True
        g._restore_connection = conn
        try:
            yield
        finally:
            g.pop("_restoring")
            g.pop("_restore_connection")
            db.session.remove()


def verify_restore_lock() -> None:
    """Archive validation can take minutes. Refuse a lost session before mutation."""
    if not has_app_context() or (conn := g.get("_restore_connection")) is None:
        return
    held = conn.scalar(
        text(
            "SELECT EXISTS (SELECT FROM pg_locks WHERE locktype = 'advisory' "
            "AND pid = pg_backend_pid() AND mode = 'ExclusiveLock' AND granted "
            "AND classid = 0 AND objid = :key AND objsubid = 1)"
        ),
        {"key": _KEY},
    )
    if not held:
        raise PauseError("Restore lock lost")


def restore_fds() -> tuple[int, ...]:
    """Keep the lock socket alive if the parent dies before pg_restore exits.

    The child never uses this descriptor. Its last close lets PostgreSQL
    release the session lock even after a hard crash of the web process.
    """
    verify_restore_lock()
    if os.name == "posix" and has_app_context() and (conn := g.get("_restore_connection")):
        return (conn.connection.driver_connection.fileno(),)
    return ()


def guard_jobstore(app: Flask, engine: Engine) -> None:
    """Also guard direct jobstore mutations outside the scheduler loop."""
    if gate := app.extensions.get(_EXTENSION):
        event.listen(engine, "begin", gate.check_transaction)


def install_restore_pause(app: Flask, engine: Engine) -> None:
    app.extensions[_EXTENSION] = RestoreGate(engine)
    app.teardown_appcontext(_release_work)

    @app.before_request
    def _admit_request():
        # The page and its assets come from disk. Refusing them showed a tab
        # reloaded during a restore one line of JSON instead of the app.
        if request.method in ("GET", "HEAD") and not request.path.startswith("/api/"):
            return None
        try:
            if app.extensions[_EXTENSION].draining:
                raise PauseError("Restore is waiting for running work")
            admit_work()
        except PauseError:
            if request.method == "GET" and request.path == "/api/v1/health":
                return jsonify(status="maintenance")
            restoring = request.endpoint and request.endpoint.endswith(
                (".restore_backup", ".restore_full_backup")
            )
            return pause_response(409 if restoring else 503)
        except (OSError, SQLAlchemyError):
            logger.warning("Cannot verify restore admission", exc_info=True)
            return pause_response(503)
        return None


def pause_response(status: int = 409):
    de = request.accept_languages.best_match(["de", "en"]) == "de"
    if status == 409:
        message = (
            "Die Wiederherstellung konnte nicht starten. Es laufen noch Schreibvorgänge oder eine andere Wiederherstellung. Bitte später erneut versuchen."
            if de
            else "Cannot start the restore while writers or another restore are active. Please try again shortly."
        )
        code = "restore_busy"
    else:
        message = (
            "Die Datenbank ist für die Wiederherstellung gesperrt. Bitte später erneut versuchen."
            if de
            else "Database access is paused for a restore. Please try again shortly."
        )
        code = "restore_paused"
    return jsonify(error=message, code=code), status, {"Retry-After": "5"}
