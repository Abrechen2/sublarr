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

logger = logging.getLogger(__name__)


def _instances(kind: str) -> list[dict]:
    import config

    getter = config.get_radarr_instances if kind == "movie" else config.get_sonarr_instances
    return list(getter() or [])


def default_instance_name(kind: str) -> str | None:
    """Name of the default (first configured) instance of ``kind`` ("series" or "movie")."""
    try:
        instances = _instances(kind)
    except Exception as exc:  # noqa: BLE001 — see scope_for
        logger.debug("instance lookup failed: %s", exc)
        return None
    return (instances[0].get("name") or "") if instances else None


def scope_for(kind: str, instance_name: str | None) -> str:
    """The ``instance_name`` key column value for ``instance_name`` ("" = default instance).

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
    if not instances or len(instances) == 1:
        return ""
    if instance_name == (instances[0].get("name") or ""):
        return ""
    return instance_name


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
