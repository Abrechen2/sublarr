"""Which key the rows of a Sonarr or Radarr instance are stored under (Forgejo #69).

Ids are only unique per instance. The tables keyed by a series or movie id carry an
``instance_name`` in their primary key. The empty name is the *default* instance, the
first one configured, whatever it is called: rows from before the scoping belong to it
and are never rewritten. Only further instances carry their own name.

An instance that is no longer configured keeps its name as scope, so its rows are not
mixed into the default instance's.

An install that never had more than one instance of a kind is the exception to all of
this: its only instance always owns the default key, whatever it is renamed or moved to,
because there is no second instance whose rows could be confused with it.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


_OWNER_KEY = "instance_scope_owner_{kind}"
_owner_cache: dict[str, str] = {}
#: Kinds whose pin is known to carry the "had several instances" mark in this process.
_multi_marked: set[str] = set()
_owner_lock = threading.Lock()


def forget_owner_cache() -> None:
    """Drop the remembered owners (tests; a new process reads them from the database)."""
    with _owner_lock:
        _owner_cache.clear()
        _multi_marked.clear()


def _instances(kind: str) -> list[dict]:
    import config

    getter = config.get_radarr_instances if kind == "movie" else config.get_sonarr_instances
    return list(getter() or [])


def configured_instance_names(kind: str) -> list[str]:
    """Names of the configured instances of ``kind`` ("series" = Sonarr, "movie" = Radarr)."""
    try:
        return [str(i.get("name") or "") for i in _instances(kind)]
    except Exception as exc:  # noqa: BLE001 — unreadable configuration: the default instance
        logger.debug("instance lookup failed: %s", exc)
        return []


def _norm_url(url: str | None) -> str:
    """Scheme and host are case-insensitive, the path is not: behind one reverse proxy
    ``/SONARR`` and ``/sonarr`` can be two instances."""
    import urllib.parse

    parsed = urllib.parse.urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme.lower()}://{host}{port}{parsed.path.rstrip('/')}"


def _read_pin(kind: str) -> dict | None:
    """The pinned owner: ``{"name", "url", "multi"}``; a bare name (first RC) is read too.

    ``multi`` says the install had several instances of the kind at some point.
    """
    import json

    from sqlalchemy.orm import Session

    from db.models.core import ConfigEntry
    from extensions import db

    with Session(db.engine) as session:
        entry = session.get(ConfigEntry, _OWNER_KEY.format(kind=kind))
    if entry is None:
        return None
    try:
        data = json.loads(entry.value)
        if isinstance(data, dict) and "name" in data:
            return {
                "name": str(data["name"]),
                "url": str(data.get("url") or ""),
                "multi": bool(data.get("multi")),
            }
    except (TypeError, ValueError):
        pass
    return {"name": entry.value, "url": "", "multi": False}


def _write_pin_raw(kind: str, value: str) -> None:
    from datetime import UTC, datetime

    from sqlalchemy.orm import Session

    from db.models.core import ConfigEntry
    from extensions import db

    # A session of its own: the caller may be in the middle of a scan or a request with
    # uncommitted work on the shared one.
    with Session(db.engine) as session:
        session.merge(
            ConfigEntry(key=_OWNER_KEY.format(kind=kind), value=value, updated_at=datetime.now(UTC))
        )
        session.commit()


def _write_pin(kind: str, owner: dict) -> None:
    import json

    _write_pin_raw(
        kind,
        json.dumps(
            {
                "name": owner["name"],
                "url": owner.get("url") or "",
                "multi": bool(owner.get("multi")),
            }
        ),
    )


def _owner(kind: str, instances: list[dict]) -> str | None:
    """The instance that owns the default ("") key, pinned the first time it is needed.

    Never derived from the current list order or count: with [A, B] A/12 is stored as
    ("", 12); reordering to [B, A] or removing B must not hand those rows to another
    instance. The pin holds the name, the address and whether the install ever had
    several instances. Two things move it:

    * the install never had a second instance and exactly one is configured: that one
      owns the default key, whatever its name or address (a rename with a new address,
      or delete and re-add, must not orphan every stored row);
    * the pinned owner is gone, exactly one instance remains and it has the same
      address: a rename.

    Removing the owner while another instance stays (or after there were several) is a
    removal, never a rename: the remaining instance keeps its own key and the owner's
    rows stay the owner's.
    """
    names = [i.get("name") or "" for i in instances]
    several = len(instances) >= 2
    with _owner_lock:
        owner = _owner_cache.get(kind)
        marked = kind in _multi_marked
    if owner is not None and (owner in names or len(names) != 1) and (marked or not several):
        return owner
    try:
        pinned = _read_pin(kind)
        if pinned is None:
            if not instances:
                return None
            pinned = {"name": names[0], "url": instances[0].get("url") or "", "multi": several}
            _write_pin(kind, pinned)
        elif several and not pinned["multi"]:
            pinned = {**pinned, "multi": True}
            _write_pin(kind, pinned)
        elif pinned["name"] not in names and len(instances) == 1:
            only = instances[0]
            renamed = pinned["url"] and _norm_url(only.get("url")) == _norm_url(pinned["url"])
            if renamed or not pinned["multi"]:
                pinned = {**pinned, "name": names[0], "url": only.get("url") or ""}
                _write_pin(kind, pinned)
    except Exception as exc:  # noqa: BLE001 — no database (tests, early boot): first instance
        logger.debug("instance owner pin unavailable: %s", exc)
        return names[0] if names else None
    with _owner_lock:
        _owner_cache[kind] = pinned["name"]
        if pinned["multi"]:
            _multi_marked.add(kind)
    return pinned["name"]


def ensure_pinned() -> None:
    """Pin the owners now, at start-up, so no later request decides it by being first."""
    for kind in ("series", "movie"):
        try:
            _owner(kind, _instances(kind))
        except Exception as exc:  # noqa: BLE001
            logger.debug("could not pin the %s instance owner: %s", kind, exc)


def default_instance_name(kind: str) -> str | None:
    """Name of the instance that owns the default key of ``kind`` ("series" or "movie")."""
    try:
        instances = _instances(kind)
    except Exception as exc:  # noqa: BLE001 — see scope_for
        logger.debug("instance lookup failed: %s", exc)
        return None
    return _owner(kind, instances)


def scope_for(kind: str, instance_name: str | None) -> str:
    """The ``instance_name`` key column value for ``instance_name`` ("" = the owner).

    Never raises: when the configuration cannot be read, everything is the default
    instance, which is what single-instance installs always were.
    """
    if not instance_name:
        return ""
    try:
        instances = _instances(kind)
    except Exception as exc:  # noqa: BLE001
        logger.debug("instance lookup failed, using the default scope: %s", exc)
        return ""
    if not instances:
        return ""
    if instance_name == _owner(kind, instances):
        return ""
    with _owner_lock:
        had_several = kind in _multi_marked
    if len(instances) == 1 and not had_several:
        # Never more than one instance: a name that is not configured (the instance's
        # former name on an old row) can only mean that same instance.
        return ""
    return instance_name


def scope_for_key(kind: str, key: int | None, instance_name: str | None) -> str:
    """``scope_for`` for one title: a negative key is a standalone title's owner key.

    Standalone titles belong to no Sonarr/Radarr, so whatever instance name a row carries
    they stay under the default key where the UI and the standalone scanner write them.
    """
    if key is not None and int(key) < 0:
        return ""
    return scope_for(kind, instance_name)


def _only_instance(kind: str) -> bool:
    """Exactly one configured instance and never more than one: every row is its own.

    A wanted row can carry the instance's former name; ``scope_for`` already reads such
    a name as the default scope, so the SQL conditions must not hide it either.
    """
    try:
        instances = _instances(kind)
        _owner(kind, instances)  # loads the "ever had several" mark from the pin
        count = len(instances)
    except Exception:  # noqa: BLE001 — unreadable configuration: judge by the stored names
        return False
    with _owner_lock:
        had_several = kind in _multi_marked
    return count == 1 and not had_several


def scope_matches(kind: str, scope_column, instance_column):
    """SQL condition: the row scope ``scope_column`` belongs to the instance in ``instance_column``.

    ``scope_column`` is the ``instance_name`` key column of one of the id-keyed tables,
    ``instance_column`` the name column of the row it is joined to (a wanted item's
    ``instance_name``). The default instance is stored as "" but a wanted item carries
    its real name, so both spellings have to meet.
    """
    import sqlalchemy as sa

    if _only_instance(kind):
        return sa.true()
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
        if _only_instance(kind):
            return sa.true()
        default = default_instance_name(kind)
        names = [""] + ([default] if default else [])
        return sa.or_(instance_column.is_(None), instance_column.in_(names))
    return instance_column == instance_name
