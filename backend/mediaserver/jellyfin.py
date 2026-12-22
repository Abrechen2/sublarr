"""Jellyfin/Emby media server backend.

Migrated from jellyfin_client.py into the MediaServer ABC. Preserves all
existing retry logic, rate limit handling, and error logging. Works for
both Jellyfin and Emby since they share the same API (X-MediaBrowser-Token).
"""

import logging
import os
import re
import time

import requests

from mediaserver.base import MediaServer, RefreshResult
from security_utils import get_with_checked_redirects

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15
MAX_RETRIES = 2
BACKOFF_BASE = 2


# A common episode title ("Pilot") can match many items; the path check picks the right one.
TITLE_SEARCH_LIMIT = 50
FOLDER_SEARCH_LIMIT = 10
SERIES_EPISODE_LIMIT = 2000
_SEASON_DIR = re.compile(r"(?:season|staffel|specials?|s)\s*\d*$", re.IGNORECASE)
_EPISODE_TITLE = re.compile(
    r"S\d+E\d+(?:-?E\d+)*\s+-\s+(?P<title>.+?)"
    r"(?:\s+(?:WEB|HDTV|Bluray|BDRip|DVD|Remux|Proper)[\w.-]*)*\s*$",
    re.IGNORECASE,
)


def _canonical(path: str | None) -> str:
    """Compare complete paths, preserving case on case-sensitive servers."""
    if not isinstance(path, str) or not path:
        return ""
    normalized = path.replace("\\", "/")
    if ".." in normalized.split("/"):
        return ""
    return normalized.rstrip("/")


def _title_folder(file_path: str) -> str:
    """Name of the series/movie folder without year and tags, e.g. ``Show (2024)`` -> ``Show``."""
    parent = os.path.dirname(file_path)
    if _SEASON_DIR.fullmatch(os.path.basename(parent)):
        parent = os.path.dirname(parent)
    return re.split(r"\s*[(\[]", os.path.basename(parent), maxsplit=1)[0].strip()


def _episode_title(stem: str) -> str:
    """Episode title from a Sonarr-style stem ``Show - S01E02 - Title WEBDL-1080p``."""
    match = _EPISODE_TITLE.search(stem)
    return match.group("title").strip() if match else ""


class JellyfinEmbyServer(MediaServer):
    """Jellyfin/Emby REST API backend."""

    name = "jellyfin"
    display_name = "Jellyfin / Emby"
    config_fields = [
        {
            "key": "url",
            "label": "Server URL",
            "type": "text",
            "required": True,
            "default": "http://localhost:8096",
            "help": "Jellyfin/Emby server URL (e.g. http://192.168.1.100:8096)",
        },
        {
            "key": "api_key",
            "label": "API Key",
            "type": "password",
            "required": True,
            "default": "",
            "help": "API key from Jellyfin Dashboard > API Keys or Emby Server > API Keys",
        },
        {
            "key": "server_type",
            "label": "Server Type",
            "type": "text",
            "required": False,
            "default": "jellyfin",
            "help": "jellyfin or emby (both use the same API)",
        },
        {
            "key": "path_mapping",
            "label": "Path Mapping",
            "type": "text",
            "required": False,
            "default": "",
            "help": "from_path:to_path for Docker volume mapping (e.g. /media:/data). "
            "Separate several pairs with ; and the longest matching from_path wins.",
        },
    ]

    def __init__(self, **config):
        super().__init__(**config)
        url = config.get("url", "http://localhost:8096")
        self.url = url.rstrip("/")
        self.api_key = config.get("api_key", "")
        self.server_type = config.get("server_type", "jellyfin")
        self.session = requests.Session()
        self.session.headers["X-MediaBrowser-Token"] = self.api_key

    def _get(self, path, params=None, timeout=REQUEST_TIMEOUT):
        """GET request with retry logic."""
        url = f"{self.url}{path}"
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = get_with_checked_redirects(
                    url,
                    session=self.session,
                    allow_loopback=True,
                    check_first_hop=False,
                    params=params,
                    timeout=timeout,
                )
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after:
                        try:
                            wait_seconds = int(retry_after)
                        except ValueError:
                            wait_seconds = 60
                    else:
                        wait_seconds = 60
                    logger.warning(
                        "Jellyfin GET %s rate limited (attempt %d), waiting %ds",
                        path,
                        attempt,
                        wait_seconds,
                    )
                    if attempt < MAX_RETRIES:
                        time.sleep(wait_seconds)
                        continue
                    else:
                        logger.error(
                            "Jellyfin GET %s rate limited after %d attempts",
                            path,
                            MAX_RETRIES,
                        )
                        return None
                resp.raise_for_status()
                return resp.json()
            except requests.ConnectionError as e:
                logger.warning("Jellyfin GET %s failed (attempt %d): %s", path, attempt, e)
            except requests.Timeout:
                logger.warning("Jellyfin GET %s timed out (attempt %d)", path, attempt)
            except Exception as e:
                logger.error("Jellyfin unexpected error on GET %s: %s", path, e)
                return None
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE * attempt)
        return None

    def _post(self, path, data=None, timeout=REQUEST_TIMEOUT):
        """POST request with retry logic."""
        url = f"{self.url}{path}"
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = self.session.post(url, json=data, timeout=timeout)
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after:
                        try:
                            wait_seconds = int(retry_after)
                        except ValueError:
                            wait_seconds = 60
                    else:
                        wait_seconds = 60
                    logger.warning(
                        "Jellyfin POST %s rate limited (attempt %d), waiting %ds",
                        path,
                        attempt,
                        wait_seconds,
                    )
                    if attempt < MAX_RETRIES:
                        time.sleep(wait_seconds)
                        continue
                    else:
                        logger.error(
                            "Jellyfin POST %s rate limited after %d attempts",
                            path,
                            MAX_RETRIES,
                        )
                        return None
                resp.raise_for_status()
                return resp.json() if resp.content else {}
            except requests.ConnectionError as e:
                logger.warning("Jellyfin POST %s failed (attempt %d): %s", path, attempt, e)
            except requests.Timeout:
                logger.warning("Jellyfin POST %s timed out (attempt %d)", path, attempt)
            except Exception as e:
                logger.error("Jellyfin unexpected error on POST %s: %s", path, e)
                return None
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE * attempt)
        return None

    def health_check(self) -> tuple[bool, str]:
        """Check if Jellyfin/Emby is reachable.

        Returns:
            (is_healthy, message) tuple
        """
        result = self._get("/System/Info/Public")
        if result is not None:
            server_name = result.get("ServerName", "Unknown")
            version = result.get("Version", "?")
            return True, f"{server_name} v{version}"
        return False, f"Cannot connect to {self.server_type.title()} at {self.url}"

    def refresh_item(
        self, file_path: str, item_type: str = "", library_fallback: bool = True
    ) -> RefreshResult:
        """Refresh metadata for a specific item by file path.

        Applies path mapping, searches for the item, then triggers refresh.
        Falls back to refresh_library() if item not found (unless
        ``library_fallback`` is False — see ``MediaServer.refresh_item``).
        """
        mapped_path = self.apply_path_mapping(file_path)
        item_id = self._search_item_by_path(mapped_path)

        if not item_id and not library_fallback:
            return RefreshResult(
                success=False,
                message=f"Item not found by path in {self.server_type.title()}: {mapped_path}",
                server_name=self.config.get("name", self.display_name),
                needs_library_refresh=True,
            )
        if not item_id:
            logger.info(
                "Item not found by path in %s, falling back to library refresh: %s",
                self.server_type.title(),
                mapped_path,
            )
            return self.refresh_library()

        result = self._post(
            f"/Items/{item_id}/Refresh",
            data={
                "Recursive": False,
                "MetadataRefreshMode": "Default",
                "ImageRefreshMode": "None",
                "ReplaceAllMetadata": False,
                "ReplaceAllImages": False,
            },
        )
        if result is not None:
            type_str = f" ({item_type})" if item_type else ""
            logger.info(
                "Triggered %s item refresh for %s%s",
                self.server_type.title(),
                item_id,
                type_str,
            )
            return RefreshResult(
                success=True,
                message=f"Refreshed item {item_id}{type_str}",
                server_name=self.config.get("name", self.display_name),
                item_id=item_id,
            )

        return RefreshResult(
            success=False,
            message=f"Failed to refresh item {item_id} on {self.server_type.title()}",
            server_name=self.config.get("name", self.display_name),
        )

    def refresh_library(self) -> RefreshResult:
        """Trigger a full library scan (fallback).

        Returns:
            RefreshResult with success status
        """
        result = self._post("/Library/Refresh")
        if result is not None:
            logger.info("Triggered %s full library refresh", self.server_type.title())
            return RefreshResult(
                success=True,
                message=f"Full library refresh triggered on {self.server_type.title()}",
                server_name=self.config.get("name", self.display_name),
            )
        return RefreshResult(
            success=False,
            message=f"Failed to trigger library refresh on {self.server_type.title()}",
            server_name=self.config.get("name", self.display_name),
        )

    def _search_item_by_path(self, file_path: str):
        """Use the server's Path filter first. Older servers may ignore it.

        Search terms only narrow the candidates. Never identify an item by
        title, basename, or a partial path, even when only one result exists.
        """
        target = _canonical(file_path)
        if not target:
            return None
        stem = os.path.splitext(os.path.basename(target))[0]
        title = _episode_title(stem)
        folder = _title_folder(target)
        queries = [{"Path": file_path, "Limit": 2}]
        for term in dict.fromkeys((title, stem)):
            if term:
                queries.append({"searchTerm": term, "Limit": TITLE_SEARCH_LIMIT})
        if folder:
            queries.append(
                {
                    "searchTerm": folder,
                    "IncludeItemTypes": "Series,Movie",
                    "Limit": FOLDER_SEARCH_LIMIT,
                }
            )
        # At most one parent can own this file. Never enumerate every series
        # named like it, or pick an arbitrary ID from duplicate exact matches.
        for query in queries:
            result = self._get(
                "/Items",
                params={
                    "Recursive": True,
                    "IncludeItemTypes": "Movie,Episode",
                    "Fields": "Path",
                    **query,
                },
            )
            if not isinstance(result, dict):
                return None
            items = [i for i in (result.get("Items") or []) if isinstance(i, dict) and i.get("Id")]
            matches = {i["Id"] for i in items if _canonical(i.get("Path")) == target}
            if matches:
                return matches.pop() if len(matches) == 1 else None
            if query.get("IncludeItemTypes") != "Series,Movie":
                continue
            series = [i for i in items if i.get("Type") == "Series"]
            parents = {
                i["Id"]
                for i in series
                if _canonical(i.get("Path"))
                and target.startswith(_canonical(i["Path"]).rstrip("/") + "/")
            }
            if not parents and len(series) == 1 and not series[0].get("Path"):
                parents.add(series[0]["Id"])
            if len(parents) == 1:
                queries.append(
                    {
                        "ParentId": parents.pop(),
                        "IncludeItemTypes": "Episode",
                        "Limit": SERIES_EPISODE_LIMIT,
                    }
                )
        return None

    def get_item_path_by_id(self, item_id: str) -> str | None:
        """Return the filesystem path for a Jellyfin/Emby item by its ID.

        Used by the play-start webhook to resolve ItemId → file path.
        Returns None if the item is not found or has no Path field.
        """
        if not isinstance(item_id, (str, int)) or not re.fullmatch(r"[a-zA-Z0-9_-]+", str(item_id)):
            return None
        # Some server versions do not expose a user-independent /Items/{id}.
        # The list endpoint supports Ids on both; verify the ID even if the
        # server ignores the filter, just as we verify the Path filter.
        result = self._get(
            "/Items", params={"Ids": str(item_id), "Fields": "Path", "Recursive": True, "Limit": 2}
        )
        if not isinstance(result, dict):
            return None
        matches = [
            row
            for row in result.get("Items") or []
            if isinstance(row, dict) and str(row.get("Id")) == str(item_id)
        ]
        if len(matches) != 1 or not _canonical(matches[0].get("Path")):
            return None
        return self.reverse_path_mapping(matches[0]["Path"])

    def get_library_roots(self) -> list[str]:
        """Library root folders from ``/Library/VirtualFolders``."""
        folders = self._get("/Library/VirtualFolders")
        if not isinstance(folders, list):
            raise RuntimeError("media server did not answer")
        return [loc for f in folders for loc in f.get("Locations") or [] if loc]

    def get_library_item_folders(self, limit: int = 500) -> list[dict]:
        """Series folders and movie folders (the directory of the movie file)."""
        result = self._get(
            "/Items",
            params={
                "Recursive": True,
                "IncludeItemTypes": "Series,Movie",
                "Fields": "Path",
                "Limit": limit,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("media server did not answer")
        folders = []
        for item in result.get("Items") or []:
            path = item.get("Path")
            if not path:
                continue
            if item.get("Type") == "Series":
                folders.append({"folder": path, "type": "series"})
            elif item.get("Type") == "Movie":
                # A movie's Path is the file; its folder is what *arr reports.
                cut = max(path.rfind("/"), path.rfind("\\"))
                folders.append({"folder": path[:cut] if cut > 0 else path, "type": "movie"})
        return folders
