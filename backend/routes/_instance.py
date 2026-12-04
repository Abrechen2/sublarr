"""The Sonarr/Radarr instance a request addresses (``?instance=``), Forgejo #69.

Ids are only unique per instance, so every endpoint that takes a series or movie id
can be told which instance the id belongs to. An absent or unknown name is the default
instance, which is what single-instance installs always used.
"""

from __future__ import annotations

import logging

from flask import has_request_context, request

logger = logging.getLogger(__name__)

SERIES = "series"
MOVIE = "movie"


def configured_instance_names(kind: str) -> list[str]:
    """Names of the configured instances of ``kind`` ("series" = Sonarr, "movie" = Radarr)."""
    import config

    getter = config.get_radarr_instances if kind == MOVIE else config.get_sonarr_instances
    try:
        return [str(i.get("name") or "") for i in (getter() or [])]
    except Exception as exc:  # noqa: BLE001 — unreadable configuration: the default instance
        logger.debug("instance lookup failed: %s", exc)
        return []


def validated_instance(kind: str, name: str | None) -> str | None:
    """``name`` when it is a configured instance of ``kind``, else None (the default)."""
    if name and name in configured_instance_names(kind):
        return name
    return None


def request_instance(kind: str, param: str = "instance") -> str | None:
    """The validated instance named by the request's query parameter, or None."""
    if not has_request_context():  # helpers also run outside a request: the default instance
        return None
    return validated_instance(kind, request.args.get(param))
