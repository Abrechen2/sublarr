"""Which key the rows of a Sonarr or Radarr instance are stored under (Forgejo #69).

Ids are only unique per instance. The tables keyed by a series or movie id carry an
``instance_name`` in their primary key. The empty name is the *default* instance, the
first one configured, whatever it is called: rows from before the scoping belong to it
and are never rewritten. Only further instances carry their own name.

An instance that is no longer configured keeps its name as scope, so its rows are not
mixed into the default instance's.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


_OWNER_KEY = "instance_scope_owner_{kind}"
_owner_cache: dict[str, str] = {}
_owner_lock = threading.Lock()


def forget_owner_cache() -> None:
    """Drop the remembered owners (tests; a new process reads them from the database)."""
    with _owner_lock:
        _owner_cache.clear()


def _instances(kind: str) -> list[dict]:
    import config

    getter = config.get_radarr_instances if kind == "movie" else config.get_sonarr_instances
    return list(getter() or [])


def _read_pin(kind: str) -> str | None:
    from sqlalchemy.orm import Session

    from db.models.core import ConfigEntry
    from extensions import db

    with Session(db.engine) as session:
        entry = session.get(ConfigEntry, _OWNER_KEY.format(kind=kind))
        return entry.value if entry is not None else None


def _write_pin(kind: str, owner: str) -> None:
    from datetime import UTC, datetime

    from sqlalchemy.orm import Session

    from db.models.core import ConfigEntry
    from extensions import db

    # A session of its own: the caller may be in the middle of a scan or a request with
    # uncommitted work on the shared one.
    with Session(db.engine) as session:
        session.merge(
            ConfigEntry(key=_OWNER_KEY.format(kind=kind), value=owner, updated_at=datetime.now(UTC))
        )
        session.commit()


def _owner(kind: str, names: list[str]) -> str | None:
    """The instance that owns the default ("") key, pinned the first time it is needed.

    Never derived from the current list order or count: with [A, B] A/12 is stored as
    ("", 12); reordering to [B, A] or removing B must not hand those rows to another
    instance (Codex review of 1.24.0). The pin is a config entry. The one exception is a
    rename: when the pinned owner is gone and exactly one instance remains, that instance
    takes over, so renaming the only instance keeps its data.
    """
    with _owner_lock:
        owner = _owner_cache.get(kind)
    if owner is not None and (owner in names or len(names) != 1):
        return owner
    try:
        pinned = _read_pin(kind)
        if pinned is None:
            if not names:
                return None
            pinned = names[0]
            _write_pin(kind, pinned)
        elif pinned not in names and len(names) == 1:
            pinned = names[0]
            _write_pin(kind, pinned)
    except Exception as exc:  # noqa: BLE001 — no database (tests, early boot): first instance
        logger.debug("instance owner pin unavailable: %s", exc)
        return names[0] if names else None
    with _owner_lock:
        _owner_cache[kind] = pinned
    return pinned


def default_instance_name(kind: str) -> str | None:
    """Name of the instance that owns the default key of ``kind`` ("series" or "movie")."""
    try:
        names = [i.get("name") or "" for i in _instances(kind)]
    except Exception as exc:  # noqa: BLE001 — see scope_for
        logger.debug("instance lookup failed: %s", exc)
        return None
    return _owner(kind, names)


def scope_for(kind: str, instance_name: str | None) -> str:
    """The ``instance_name`` key column value for ``instance_name`` ("" = the owner).

    Never raises: when the configuration cannot be read, everything is the default
    instance, which is what single-instance installs always were.
    """
    if not instance_name:
        return ""
    try:
        names = [i.get("name") or "" for i in _instances(kind)]
    except Exception as exc:  # noqa: BLE001
        logger.debug("instance lookup failed, using the default scope: %s", exc)
        return ""
    if not names:
        return ""
    return "" if instance_name == _owner(kind, names) else instance_name


def scope_matches(kind: str, scope_column, instance_column):
    """SQL condition: the row scope ``scope_column`` belongs to the instance in ``instance_column``.

    ``scope_column`` is the ``instance_name`` key column of one of the id-keyed tables,
    ``instance_column`` the name column of the row it is joined to (a wanted item's
    ``instance_name``). The default instance is stored as "" but a wanted item carries
    its real name, so both spellings have to meet.
    """
    import sqlalchemy as sa

    default = default_instance_name(kind)
    default_names = [""] + ([default] if default else [])
    return sa.or_(
        scope_column == instance_column,
        sa.and_(
            scope_column == "",
            sa.or_(instance_column.is_(None), instance_column.in_(default_names)),
        ),
    )


def instance_filter(kind: str, instance_column, instance_name: str | None):
    """SQL condition: the row in ``instance_column`` (a wanted item's ``instance_name``) belongs to ``instance_name``.

    None and the default instance's real name match "", NULL and that name, because
    wanted items written before the scoping carry no instance. Any other name matches
    exactly.
    """
    import sqlalchemy as sa

    if scope_for(kind, instance_name) == "":
        default = default_instance_name(kind)
        names = [""] + ([default] if default else [])
        return sa.or_(instance_column.is_(None), instance_column.in_(names))
    return instance_column == instance_name
