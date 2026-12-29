"""Shoko Server v3 REST API client.

Shoko is an AniDB-backed anime collection manager. Because Shoko already
matches every physical file to its exact AniDB anime + AniDB episode (and
therefore the AniDB absolute-episode number), it is an *authoritative*
source for the IDs Sublarr otherwise has to guess via the fuzzy AniDB
resolution chain in ``anidb_mapper`` / ``metadata_enrichers``.

This client is deliberately thin and follows the same shape as the other
metadata/media-server clients in the codebase (see ``metadata/tvdb_client.py``
and ``mediaserver/jellyfin.py``): a ``requests.Session`` with per-request
retry/429 handling, private ``_get``/``_post`` helpers that return ``None``
on failure instead of raising, and typed public methods.

Auth: Shoko v3 accepts an ``apikey`` — either supplied directly (a persistent
API key) or obtained by logging in with user/pass/device. Login goes to
``POST /api/v3/Auth/SignIn`` first and falls back to the legacy
``POST /api/auth`` for older servers. The key is sent as the ``apikey``
header on every request.

Endpoints used (Shoko Server v3):
    POST /api/v3/Auth/SignIn                        -> {"Token": "..."}
    POST /api/auth                                  -> {"apikey": "..."} (legacy fallback)
    GET  /api/v3/Init/Status                        -> server state (no auth)
    GET  /api/v3/ManagedFolder                      -> auth probe + scan targets (Shoko 6)
    GET  /api/v3/ImportFolder                       -> same, Shoko 5 and older
    GET  /api/v3/File/PathEndsWith?path=&include=XRefs
    GET  /api/v3/Series/{id}                        -> IDs.AniDB
    GET  /api/v3/Episode/{id}                       -> IDs.AniDB + AniDB.EpisodeNumber
    POST /api/v3/File/{id}/Rescan
    GET  /api/v3/ManagedFolder/{id}/Scan            (ImportFolder on Shoko 5)

License: GPL-3.0
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15
MAX_RETRIES = 2
#: The folder list: Shoko 6 renamed ``ImportFolder`` to ``ManagedFolder``; try the new name first.
FOLDER_PATHS = ("/api/v3/ManagedFolder", "/api/v3/ImportFolder")
BACKOFF_BASE = 2
#: AniDB episode type of a regular episode: "Episode" in Shoko 5.3 and 6, "Normal" before.
_NORMAL_EPISODE_TYPES = frozenset({"episode", "normal"})
# Shown by the connection test and translated in the UI (serverTexts.de.json).
NOT_ADMIN_MESSAGE = (
    "Shoko is connected, but this account is not an admin, so rescan and folder scan "
    "will fail. Use an admin account."
)


@dataclass
class ShokoFileIDs:
    """Authoritative AniDB identifiers Shoko holds for a physical file."""

    file_id: int | None = None
    anidb_anime_id: int | None = None
    anidb_episode_id: int | None = None
    # AniDB numbers normal episodes 1..N within each anime entry. A second cour
    # or a sequel starts at 1 again, so this is not the series-wide number.
    anidb_episode_no: int | None = None


class ShokoClient:
    """Minimal client for the Shoko Server v3 REST API."""

    def __init__(
        self,
        url: str,
        api_key: str = "",
        username: str = "",
        password: str = "",
    ):
        self.url = (url or "").rstrip("/")
        self._api_key = api_key or ""
        self._username = username or ""
        self._password = password or ""
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"
        if self._api_key:
            self.session.headers["apikey"] = self._api_key

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    def _ensure_auth(self) -> bool:
        """Ensure an apikey is set, logging in with user/pass if needed.

        Tries the v3 ``Auth/SignIn`` endpoint first; older Shoko servers
        without it (404) get the legacy ``/api/auth`` call. Returns True when
        an apikey is available on the session (#193).
        """
        if self._api_key:
            return True
        if not (self._username and self._password):
            return False
        key = self._sign_in_v3() or self._sign_in_legacy()
        if key:
            self._api_key = key
            self.session.headers["apikey"] = key
            return True
        return False

    def _sign_in_v3(self) -> str | None:
        """``POST /api/v3/Auth/SignIn`` — current Shoko login, returns a token."""
        data = self._post_login(
            "/api/v3/Auth/SignIn",
            {"user": self._username, "password": self._password, "device": "Sublarr"},
        )
        if not isinstance(data, dict):
            return None
        return data.get("Token") or data.get("token")

    def _sign_in_legacy(self) -> str | None:
        """``POST /api/auth`` — legacy login kept for older Shoko servers."""
        data = self._post_login(
            "/api/auth",
            {"user": self._username, "pass": self._password, "device": "Sublarr"},
        )
        if not isinstance(data, dict):
            return None
        return data.get("apikey")

    def _post_login(self, path: str, payload: dict) -> dict | None:
        try:
            resp = self.session.post(
                f"{self.url}{path}",
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
            if resp.status_code == 404:
                # Endpoint not present on this Shoko version — caller falls back.
                logger.debug("Shoko login endpoint %s not available (404)", path)
                return None
            if resp.status_code in (400, 401):
                logger.warning(
                    "Shoko login at %s%s rejected (HTTP %d) — check username/password",
                    self.url,
                    path,
                    resp.status_code,
                )
                return None
            if resp.status_code >= 300:
                logger.warning(
                    "Shoko login at %s%s failed: HTTP %d", self.url, path, resp.status_code
                )
                return None
            return resp.json()
        except Exception as e:  # noqa: BLE001 — auth failure is non-fatal
            logger.warning("Shoko auth failed at %s%s: %s", self.url, path, e)
            return None

    # ------------------------------------------------------------------
    # HTTP helpers (return None on failure, never raise)
    # ------------------------------------------------------------------
    def _request(self, method: str, path: str, params=None, timeout=REQUEST_TIMEOUT):
        url = f"{self.url}{path}"
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = self.session.request(method, url, params=params, timeout=timeout)
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        wait_seconds = int(retry_after) if retry_after else 60
                    except ValueError:
                        wait_seconds = 60
                    logger.warning(
                        "Shoko %s %s rate limited (attempt %d), waiting %ds",
                        method,
                        path,
                        attempt,
                        wait_seconds,
                    )
                    if attempt < MAX_RETRIES:
                        time.sleep(wait_seconds)
                        continue
                    return None
                resp.raise_for_status()
                if not resp.content:
                    return {}
                return resp.json()
            except requests.ConnectionError as e:
                logger.warning("Shoko %s %s failed (attempt %d): %s", method, path, attempt, e)
            except requests.Timeout:
                logger.warning("Shoko %s %s timed out (attempt %d)", method, path, attempt)
            except Exception as e:  # noqa: BLE001 — bubble up as None
                logger.error("Shoko unexpected error on %s %s: %s", method, path, e)
                return None
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE * attempt)
        return None

    def _get(self, path, params=None, timeout=REQUEST_TIMEOUT):
        return self._request("GET", path, params=params, timeout=timeout)

    def _post(self, path, params=None, timeout=REQUEST_TIMEOUT):
        return self._request("POST", path, params=params, timeout=timeout)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def health_check(self) -> tuple[bool, str]:
        """Check that Shoko is reachable (and, if secured, that auth works).

        ``/api/v3/Init/Status`` needs no auth, so it verifies reachability.
        A subsequent authenticated call confirms the apikey when credentials
        are configured.
        """
        status = self._get("/api/v3/Init/Status")
        if status is None:
            return False, f"Cannot connect to Shoko at {self.url}"

        state = ""
        if isinstance(status, dict):
            state = status.get("State", "") or status.get("state", "")

        # Confirm auth when we have (or can obtain) an apikey.
        if self._api_key or (self._username and self._password):
            if not self._ensure_auth():
                return False, "Shoko reachable but authentication failed"
            probe_ok, probe_detail = self._probe_auth()
            if not probe_ok:
                return False, f"Shoko reachable but {probe_detail}"
            if self._is_not_admin():
                return False, NOT_ADMIN_MESSAGE

        suffix = f" ({state})" if state else ""
        return True, f"Connected to Shoko at {self.url}{suffix}"

    def _probe_auth(self) -> tuple[bool, str]:
        """Verify the apikey against an authenticated endpoint.

        Uses the folder list (``ManagedFolder`` since Shoko 6, ``ImportFolder`` before) — cheap and
        already part of this client's surface. The previous probe hit
        ``/api/v3/Dashboard``, which has no root GET route and 404s on every
        server, making a valid key look rejected (#193). Only a 401/403 is
        reported as a bad key; other failures are named for what they are.
        """
        try:
            for folder_path in FOLDER_PATHS:
                resp = self.session.get(f"{self.url}{folder_path}", timeout=REQUEST_TIMEOUT)
                if resp.status_code != 404:
                    break
        except requests.RequestException as e:
            return False, f"auth probe failed: {e}"
        if resp.status_code in (401, 403):
            return False, "apikey rejected"
        if resp.status_code == 429:
            # Throttling says nothing about the key. This deliberately does not
            # go through _request: that would sleep out the Retry-After inside
            # a health check, and it collapses every failure into None, which
            # is the distinction this probe exists to make.
            return False, "shoko is rate limiting (try again shortly)"
        if not resp.ok:
            return False, f"auth probe got HTTP {resp.status_code}"
        return True, ""

    def _is_not_admin(self) -> bool:
        """True only when Shoko says the account lacks admin rights.

        Lookups work without them, rescan and folder scan do not. A server that
        cannot answer (older, or a failed request) is not reported as non-admin.
        """
        try:
            resp = self.session.get(f"{self.url}/api/v3/User/Current", timeout=REQUEST_TIMEOUT)
            user = resp.json() if resp.ok else None
        except (requests.RequestException, ValueError) as e:
            logger.debug("Shoko admin check failed at %s: %s", self.url, e)
            return False
        return isinstance(user, dict) and user.get("IsAdmin") is False

    def get_file_ids_by_path(self, file_path: str) -> ShokoFileIDs | None:
        """Resolve a physical file to its authoritative AniDB IDs.

        Looks the file up by the tail of its path (``PathEndsWith`` matches on
        a path suffix, so it is robust to differing mount roots between Shoko
        and Sublarr). Returns ``None`` when the file is unknown to Shoko or
        Shoko is unreachable.
        """
        if not file_path:
            return None
        if not self._ensure_auth() and (self._username or self._password):
            # Credentials were given but login failed — treat as unavailable.
            return None

        # Request two candidates to detect collisions. Never retry a missed
        # parent as a bare filename: this lookup can trigger a file rescan.
        parts = file_path.replace("\\", "/").rstrip("/").split("/")
        if len(parts) < 2 or not parts[-2] or ".." in parts:
            return None
        # grandparent/parent/file first; without season folders the
        # grandparent is the library root, which Shoko often names
        # differently, so a miss (not a collision) retries parent/file.
        import re

        needles = ["/".join(parts[-3:]).lstrip("/")]
        if not re.fullmatch(
            r"(?:s(?:eason)?|staffel|saison|temporada)[ ._-]*[0-9]+|specials", parts[-2], re.I
        ):
            needles.append("/".join(parts[-2:]))
        files = None
        for needle in dict.fromkeys(needles):
            files = self._get(
                "/api/v3/File/PathEndsWith",
                params={"path": needle, "include": "XRefs", "limit": 2},
            )
            if files != []:
                break
        if not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], dict):
            return None
        file_obj = files[0]
        ids = ShokoFileIDs(file_id=_as_int(file_obj.get("ID")))
        xref = _first_cross_reference(file_obj)
        if xref is None:
            return ids if ids.file_id else None

        ids.anidb_anime_id = _extract_anidb_anime_id(xref)
        ids.anidb_episode_id = _extract_anidb_episode_id(xref)

        # The episode's number within its AniDB entry is not part of the file
        # xref; fetch it from the episode when we have a Shoko episode id.
        shoko_episode_id = _extract_shoko_episode_id(xref)
        if shoko_episode_id:
            ids.anidb_episode_no = self._get_anidb_episode_number(shoko_episode_id)

        return ids

    def _get_anidb_episode_number(self, shoko_episode_id: int) -> int | None:
        """Return the AniDB episode number for a Shoko episode id (normal episodes only)."""
        # Shoko leaves the AniDB block out unless it is asked for.
        ep = self._get(f"/api/v3/Episode/{shoko_episode_id}", params={"includeDataFrom": "AniDB"})
        if not isinstance(ep, dict):
            return None
        anidb = ep.get("AniDB")
        if not isinstance(anidb, dict):
            return None
        # Only normal episodes carry a meaningful number; specials,
        # OPs/EDs, trailers etc. are numbered in their own AniDB namespace.
        ep_type = str(anidb.get("Type", "") or "").lower()
        if ep_type and ep_type not in _NORMAL_EPISODE_TYPES:
            return None
        return _as_int(anidb.get("EpisodeNumber"))

    def rescan_file_by_path(self, file_path: str) -> bool:
        """Trigger a rescan of the file at ``file_path`` so Shoko re-reads sidecars."""
        ids = self.get_file_ids_by_path(file_path)
        if not ids or not ids.file_id:
            return False
        result = self._post(f"/api/v3/File/{ids.file_id}/Rescan")
        return result is not None

    def refresh_library(self) -> bool:
        """Trigger a scan of every import folder (fallback when a file is unknown)."""
        if not self._ensure_auth() and (self._username or self._password):
            return False
        for folder_path in FOLDER_PATHS:
            folders = self._get(folder_path)
            if isinstance(folders, list) and folders:
                break
        else:
            return False
        ok = False
        for folder in folders:
            folder_id = _as_int(folder.get("ID"))
            if folder_id and self._get(f"{folder_path}/{folder_id}/Scan") is not None:
                ok = True
        return ok


# ---------------------------------------------------------------------------
# Cross-reference parsing helpers
#
# The exact nesting of a File's cross-references has shifted across Shoko
# releases, so these read defensively: they accept both a flat shape
# (``AnidbAnimeID`` / ``AnidbEpisodeID`` integers) and the nested
# ``SeriesID`` / ``EpisodeIDs`` objects that expose an ``AniDB`` field.
# ---------------------------------------------------------------------------
def _as_int(value) -> int | None:
    try:
        if value is None:
            return None
        ivalue = int(value)
        return ivalue if ivalue > 0 else None
    except (TypeError, ValueError):
        return None


def _first_cross_reference(file_obj: dict) -> dict | None:
    if not isinstance(file_obj, dict):
        return None
    xrefs = file_obj.get("SeriesIDs")
    if isinstance(xrefs, list) and xrefs and isinstance(xrefs[0], dict):
        return xrefs[0]
    return None


def _extract_anidb_anime_id(xref: dict) -> int | None:
    # Flat shape (ReleaseCrossReference): {"AnidbAnimeID": 123, ...}
    flat = _as_int(xref.get("AnidbAnimeID"))
    if flat:
        return flat
    # Nested shape: {"SeriesID": {"AniDB": 123, "ID": <shoko>}}
    series_id = xref.get("SeriesID")
    if isinstance(series_id, dict):
        return _as_int(series_id.get("AniDB"))
    # Some builds expose SeriesID as the plain AniDB int.
    return _as_int(series_id)


def _extract_anidb_episode_id(xref: dict) -> int | None:
    # Flat shape
    flat = _as_int(xref.get("AnidbEpisodeID"))
    if flat:
        return flat
    # Nested shape: {"EpisodeIDs": [{"AniDB": 456, "ID": <shoko>}]}
    episode_ids = xref.get("EpisodeIDs")
    if isinstance(episode_ids, list) and episode_ids and isinstance(episode_ids[0], dict):
        return _as_int(episode_ids[0].get("AniDB"))
    return None


def _extract_shoko_episode_id(xref: dict) -> int | None:
    episode_ids = xref.get("EpisodeIDs")
    if isinstance(episode_ids, list) and episode_ids and isinstance(episode_ids[0], dict):
        return _as_int(episode_ids[0].get("ID"))
    return None
