"""Config entries database operations -- delegating to SQLAlchemy repository."""

from contextlib import contextmanager
from contextvars import ContextVar

from db.repositories.config import ConfigRepository

_repo = None
_snapshot = ContextVar("config_read_snapshot", default=None)


@contextmanager
def read_snapshot():
    """Share one configuration read within a synchronous, read-only operation."""
    token = _snapshot.set({})
    try:
        yield
    finally:
        _snapshot.reset(token)


def _get_repo():
    global _repo
    if _repo is None:
        _repo = ConfigRepository()
    return _repo


def save_config_entry(key: str, value: str):
    """Save a config entry to the database."""
    return _get_repo().save_config_entry(key, value)


def save_config_entries(entries: dict[str, str]) -> None:
    """Save several config entries atomically."""
    return _get_repo().save_config_entries(entries)


def get_config_entry(key: str):
    """Get a config entry from the database."""
    return _get_repo().get_config_entry(key)


def get_all_config_entries() -> dict:
    """Get all config entries."""
    cache = _snapshot.get()
    if cache is None:
        return _get_repo().get_all_config_entries()
    if "values" not in cache:
        cache["values"] = _get_repo().get_all_config_entries()
    return dict(cache["values"])
