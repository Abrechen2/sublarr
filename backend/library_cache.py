"""Stale-while-revalidate cache for the Sonarr/Radarr library listing.

Fetching the full series or movie list from the arr instance takes seconds on a
large library (1.7 s for 1700 series, measured on prod) and used to happen on every
``GET /library``. The slim listing changes rarely, so it is served from memory:
fresh for ``FRESH_SECONDS``, then served stale while one background refresh runs.
A scheduler job refreshes every client's list every ``REFRESH_INTERVAL_MINUTES``
(far below ``MAX_STALE_SECONDS``), so an open Studio normally never waits on the
arr instance; the synchronous path only remains for a cold start or a long outage.

A failed or empty refresh discards the list instead of keeping it as current.
Gunicorn runs one worker (Dockerfile), so one cache per client is the whole story.
"""

import logging
import threading
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

FRESH_SECONDS = 30
MAX_STALE_SECONDS = 3600
REFRESH_INTERVAL_MINUTES = 20

Fetch = Callable[[], list[dict]]


class LibraryListCache:
    """Holds one listing; reads return copies so callers may enrich them."""

    def __init__(self, fresh: float = FRESH_SECONDS, max_stale: float = MAX_STALE_SECONDS):
        self._fresh = fresh
        self._max_stale = max_stale
        self._lock = threading.Lock()  # guards the state below
        self._fetch_lock = threading.Lock()  # one arr fetch at a time
        self._items: list[dict] | None = None
        self._stamp = 0.0
        self._generation = 0
        self._refreshing = False

    def get(self, fetch: Fetch, force: bool = False) -> list[dict]:
        with self._lock:
            age = time.monotonic() - self._stamp
            if self._items is not None and not force:
                if age < self._fresh:
                    return self._copy()
                if age < self._max_stale:
                    self._start_refresh(fetch)
                    return self._copy()
            generation = self._generation
        return self._fetch(fetch, None if force else generation)

    def refresh_now(self, fetch: Fetch) -> None:
        """Fetch synchronously and store (scheduler, start-up warm-up)."""
        self._fetch(fetch, None)

    def refresh_in_background(self, fetch: Fetch) -> None:
        """Start a refresh and keep serving the current list meanwhile (webhooks)."""
        with self._lock:
            self._start_refresh(fetch)

    def invalidate(self) -> None:
        with self._lock:
            self._items = None

    def _fetch(self, fetch: Fetch, seen_generation: int | None) -> list[dict]:
        """One arr fetch at a time; a caller that waited reuses the winner's result."""
        with self._fetch_lock:
            with self._lock:
                if seen_generation is not None and self._generation != seen_generation:
                    return self._copy()
            try:
                items = fetch()
            except Exception:
                self.invalidate()
                raise
            with self._lock:
                self._generation += 1
                # An empty answer is an outage as often as an empty library.
                if items:
                    self._items = items
                    self._stamp = time.monotonic()
                else:
                    self._items = None
                return self._copy()

    def _copy(self) -> list[dict]:
        return [dict(item) for item in self._items or []]

    def _start_refresh(self, fetch: Fetch) -> None:
        """Caller holds ``_lock``."""
        if self._refreshing:
            return
        self._refreshing = True
        threading.Thread(target=self._refresh, args=(fetch,), daemon=True).start()

    def _refresh(self, fetch: Fetch) -> None:
        try:
            self._fetch(fetch, None)
        except Exception as exc:
            logger.warning("Library refresh failed, dropping the cached list: %s", exc)
        finally:
            with self._lock:
                self._refreshing = False


def _clients():
    """Every Sonarr/Radarr client that currently exists, default first."""
    import radarr_client
    import sonarr_client

    clients = []
    for module, getter in (
        (sonarr_client, "get_sonarr_client"),
        (radarr_client, "get_radarr_client"),
    ):
        try:
            default = getattr(module, getter)()
        except Exception as exc:
            logger.warning("Library cache: no default client: %s", exc)
            default = None
        found = [default] if default else []
        found += [c for c in list(module._clients_cache.values()) if c is not default]
        clients.extend(found)
    return clients


def refresh_library_caches() -> None:
    """Refresh every client's listing; start-up warm-up and scheduler job."""
    for client in _clients():
        try:
            client.library_cache.refresh_now(lambda c=client: c.get_library_info(anime_only=False))
        except Exception as exc:
            logger.warning("Library cache refresh failed: %s", exc)


def refresh_library_cache_of(client) -> None:
    """After an arr webhook: refresh that client's listing without blocking the caller."""
    if client is not None:
        client.library_cache.refresh_in_background(
            lambda: client.get_library_info(anime_only=False)
        )
