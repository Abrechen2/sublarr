"""Small, request-independent snapshots of work in the current worker."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

_lock = Lock()
_active: dict[object, dict] = {}
_current = ContextVar("live_activity", default=None)


@contextmanager
def track(kind, path, *, job_id=None, target=None):
    """Use a separate key per invocation, even for parallel searches of the same file."""
    key = object()
    token = _current.set(key)
    with _lock:
        _active[key] = dict(kind=kind, path=path, job_id=job_id, target=target)
    try:
        yield
    finally:
        _current.reset(token)
        with _lock:
            _active.pop(key, None)


def update(**fields):
    with _lock:
        row = _active.get(_current.get())
        if row is not None:
            row.update(fields)


def snapshot(kind):
    with _lock:
        return [row.copy() for row in _active.values() if row["kind"] == kind]


@contextmanager
def downloading(provider):
    """Report just the download interval within a search, even on provider errors."""
    key = _current.get()
    with _lock:
        row = _active.get(key)
        if row is not None and row["kind"] == "wanted_search":
            row["provider"] = provider
    try:
        yield
    finally:
        with _lock:
            if row is not None:
                row.pop("provider", None)
