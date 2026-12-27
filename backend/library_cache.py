"""Stale-while-revalidate cache for the Sonarr/Radarr library listing.

Fetching the full series or movie list from the arr instance takes seconds on a
large library (1.7 s for 1700 series, measured on prod) and used to happen on every
``GET /library``. The slim listing changes rarely, so it is served from memory:
fresh for ``FRESH_SECONDS``, then served stale while one background refresh runs,
and refetched synchronously only once it is older than ``MAX_STALE_SECONDS``.
A failed or empty refresh discards the list instead of keeping it as current.
"""

import logging
import threading
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

FRESH_SECONDS = 30
MAX_STALE_SECONDS = 3600


class LibraryListCache:
    """Holds one listing; ``get`` returns copies so callers may enrich them."""

    def __init__(self, fresh: float = FRESH_SECONDS, max_stale: float = MAX_STALE_SECONDS):
        self._fresh = fresh
        self._max_stale = max_stale
        self._lock = threading.Lock()
        self._items: list[dict] | None = None
        self._stamp = 0.0
        self._refreshing = False

    def get(self, fetch: Callable[[], list[dict]], force: bool = False) -> list[dict]:
        with self._lock:
            age = time.monotonic() - self._stamp
            if self._items is not None and not force:
                if age < self._fresh:
                    return self._copy()
                if age < self._max_stale:
                    self._start_refresh(fetch)
                    return self._copy()
            # Cold, expired or forced: the lock makes concurrent callers wait for
            # this one fetch instead of each pulling the full list.
            items = fetch()
            self._store(items)
            return self._copy()

    def invalidate(self) -> None:
        with self._lock:
            self._items = None

    def _copy(self) -> list[dict]:
        return [dict(item) for item in self._items or []]

    def _store(self, items: list[dict]) -> None:
        # An empty answer is an outage as often as an empty library; never pin it.
        if items:
            self._items = items
            self._stamp = time.monotonic()
        else:
            self._items = None

    def _start_refresh(self, fetch: Callable[[], list[dict]]) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        threading.Thread(target=self._refresh, args=(fetch,), daemon=True).start()

    def _refresh(self, fetch: Callable[[], list[dict]]) -> None:
        try:
            items = fetch()
            with self._lock:
                # An empty answer drops the old list too: stale data must never
                # pass as current while the arr instance is down.
                self._store(items)
        except Exception as exc:
            logger.warning("Library refresh failed, dropping the cached list: %s", exc)
            self.invalidate()
        finally:
            with self._lock:
                self._refreshing = False


def warm_library_caches() -> None:
    """Fill the caches of the default Sonarr/Radarr clients (startup, background)."""
    from radarr_client import get_radarr_client
    from sonarr_client import get_sonarr_client

    for get_client in (get_sonarr_client, get_radarr_client):
        try:
            client = get_client()
            if client:
                client.library_cache.get(lambda c=client: c.get_library_info(anime_only=False))
        except Exception as exc:
            logger.warning("Library cache warm-up failed: %s", exc)
