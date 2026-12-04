"""Suggest ``path_mapping`` pairs by comparing *arr paths with media server paths.

Read-only: nothing here saves a setting. A folder that both Sonarr/Radarr and the
media server know by the same name (``Show (2020)``) shows how their parent
folders relate, and that relation is the ``remote=local`` pair for the
``path_mapping`` setting. The user always confirms and saves.
"""

import logging
import os
import re
from collections import Counter

logger = logging.getLogger(__name__)

_MEDIA_ITEM_LIMIT = 500
_SEPARATORS = re.compile(r"[\\/]")


def _split(path: str) -> tuple[str, str] | None:
    """``(parent, name)`` of a folder path, keeping the original separators."""
    stripped = (path or "").rstrip("\\/")
    matches = list(_SEPARATORS.finditer(stripped))
    if not matches:
        return None
    cut = matches[-1].start()
    parent, name = stripped[:cut], stripped[cut + 1 :]
    if not name:
        return None
    return (parent or stripped[: cut + 1], name)


def _arr_folders(clients: dict, kind: str) -> list[tuple[str, str]]:
    """``(source, folder)`` for every series (``kind='series'``) or movie."""
    folders = []
    for name, client in clients.items():
        try:
            items = client.get_series() if kind == "series" else client.get_movies()
        except Exception as exc:
            logger.debug("path-mapping suggest: %s %s unavailable: %s", kind, name, exc)
            continue
        label = f"{'sonarr' if kind == 'series' else 'radarr'}:{name}"
        folders.extend((label, i["path"]) for i in items or [] if i.get("path"))
    return folders


def _vote(
    arr: list[tuple[str, str]],
    media: dict[str, list[str]],
    kind: str,
    votes: dict,
    examples: dict,
) -> None:
    for server, folders in media.items():
        by_name: dict[str, list[str]] = {}
        for folder in folders:
            parts = _split(folder)
            if parts:
                by_name.setdefault(parts[1].casefold(), []).append(folder)
        for source, arr_path in arr:
            arr_parts = _split(arr_path)
            if not arr_parts:
                continue
            candidates = by_name.get(arr_parts[1].casefold(), [])
            if len(candidates) != 1:  # unknown or ambiguous name: no evidence
                continue
            ms_path = candidates[0]
            ms_parent = _split(ms_path)[0]
            key = (kind, server, arr_parts[0], ms_parent)
            votes[key] += 1
            examples.setdefault(key, (source, arr_path, ms_path))


def collect_suggestions(media_servers: dict, sonarr_clients: dict, radarr_clients: dict) -> dict:
    """Return ``{"suggestions": [...], "reason": str | None, "errors": [...]}``."""
    result: dict = {"suggestions": [], "reason": None, "errors": []}
    if not media_servers:
        result["reason"] = "no_media_server"
        return result
    if not sonarr_clients and not radarr_clients:
        result["reason"] = "no_arr"
        return result

    media: dict[str, dict[str, list[str]]] = {"series": {}, "movie": {}}
    for name, server in media_servers.items():
        try:
            items = server.get_library_item_folders(limit=_MEDIA_ITEM_LIMIT)
        except Exception as exc:
            logger.debug("path-mapping suggest: media server %s failed: %s", name, exc)
            result["errors"].append({"source": name, "error": "media_server_unreachable"})
            continue
        for item in items or []:
            media[item["type"]].setdefault(name, []).append(item["folder"])

    votes: Counter = Counter()
    examples: dict = {}
    _vote(_arr_folders(sonarr_clients, "series"), media["series"], "series", votes, examples)
    _vote(_arr_folders(radarr_clients, "movie"), media["movie"], "movie", votes, examples)

    if not votes:
        result["reason"] = (
            "media_server_unreachable" if result["errors"] else "no_matching_folders"
        )
        return result

    # Per (kind, server, arr parent) keep the media parent with the most votes;
    # a tie is ambiguous and is not guessed.
    grouped: dict[tuple, list[tuple[int, str]]] = {}
    for (kind, server, arr_parent, ms_parent), n in votes.items():
        grouped.setdefault((kind, server, arr_parent), []).append((n, ms_parent))
    identical = 0
    for (kind, server, arr_parent), options in sorted(grouped.items()):
        options.sort(reverse=True)
        if len(options) > 1 and options[0][0] == options[1][0]:
            continue
        count, ms_parent = options[0]
        if arr_parent.casefold() == ms_parent.casefold():
            identical += 1
            continue
        source, arr_path, ms_path = examples[(kind, server, arr_parent, ms_parent)]
        result["suggestions"].append(
            {
                "kind": kind,
                "mapping": f"{arr_parent}={ms_parent}",
                "remote": arr_parent,
                "local": ms_parent,
                "evidence": {
                    "source": source,
                    "arr_path": arr_path,
                    "media_server": server,
                    "media_server_path": ms_path,
                    "matched_folders": count,
                    # Sublarr must see the media server's path for the pair to work.
                    "local_exists": os.path.isdir(ms_parent),
                },
            }
        )
    if not result["suggestions"]:
        result["reason"] = "already_identical" if identical else "no_matching_folders"
    return result
