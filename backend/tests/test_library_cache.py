"""LibraryListCache: fresh hits, stale-while-revalidate, outage handling."""

import threading
import time

from library_cache import LibraryListCache


def _fetcher(*answers):
    calls = {"n": 0}

    def fetch():
        value = answers[min(calls["n"], len(answers) - 1)]
        calls["n"] += 1
        if isinstance(value, Exception):
            raise value
        return value

    return fetch, calls


def test_fresh_hit_fetches_once_and_returns_copies():
    cache = LibraryListCache(fresh=60)
    fetch, calls = _fetcher([{"id": 1}])
    first = cache.get(fetch)
    first[0]["missing_count"] = 9
    assert cache.get(fetch) == [{"id": 1}]
    assert calls["n"] == 1


def test_force_refetches():
    cache = LibraryListCache(fresh=60)
    fetch, calls = _fetcher([{"id": 1}], [{"id": 2}])
    cache.get(fetch)
    assert cache.get(fetch, force=True) == [{"id": 2}]
    assert calls["n"] == 2


def test_stale_is_served_while_refreshing():
    cache = LibraryListCache(fresh=0, max_stale=60)
    fetch, _ = _fetcher([{"id": 1}], [{"id": 2}])
    cache.get(fetch)
    assert cache.get(fetch) == [{"id": 1}]  # stale answer, refresh started
    for _ in range(100):
        if cache.get(fetch) == [{"id": 2}]:
            break
        time.sleep(0.01)
    else:
        raise AssertionError("background refresh never landed")


def test_failed_refresh_discards_stale_list():
    cache = LibraryListCache(fresh=0, max_stale=60)
    fetch, _ = _fetcher([{"id": 1}], RuntimeError("down"), [])
    cache.get(fetch)
    cache.get(fetch)  # starts the failing refresh
    for _ in range(100):
        if cache._items is None:
            break
        time.sleep(0.01)
    assert cache._items is None
    assert cache.get(fetch) == []  # outage shows as empty, not as the old list


def test_concurrent_cold_callers_share_one_fetch():
    cache = LibraryListCache(fresh=60)
    calls = {"n": 0}

    def fetch():
        calls["n"] += 1
        time.sleep(0.1)
        return [{"id": 1}]

    threads = [threading.Thread(target=cache.get, args=(fetch,)) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert calls["n"] == 1


def test_failed_forced_fetch_discards_old_list():
    cache = LibraryListCache(fresh=60)
    fetch, _ = _fetcher([{"id": 1}], RuntimeError("down"), [{"id": 3}])
    cache.get(fetch)
    try:
        cache.get(fetch, force=True)
    except RuntimeError:
        pass
    else:
        raise AssertionError("fetch error must reach the caller")
    assert cache._items is None
    assert cache.get(fetch) == [{"id": 3}]  # refetched, the old list is gone


def test_failed_expired_fetch_discards_old_list():
    cache = LibraryListCache(fresh=0, max_stale=0)
    fetch, _ = _fetcher([{"id": 1}], RuntimeError("down"))
    cache.get(fetch)
    try:
        cache.get(fetch)
    except RuntimeError:
        pass
    assert cache._items is None


def test_refresh_now_serves_the_old_list_until_it_lands():
    cache = LibraryListCache(fresh=60)
    cache.get(lambda: [{"id": 1}])
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(2)
        return [{"id": 2}]

    worker = threading.Thread(target=cache.refresh_now, args=(slow,))
    worker.start()
    started.wait(2)
    assert cache.get(slow) == [{"id": 1}]  # not blocked by the running refresh
    release.set()
    worker.join()
    assert cache.get(slow) == [{"id": 2}]


def test_refresh_in_background_picks_up_a_new_title():
    cache = LibraryListCache(fresh=60)
    cache.get(lambda: [{"id": 1}])
    cache.refresh_in_background(lambda: [{"id": 1}, {"id": 2}])
    for _ in range(100):
        if len(cache.get(lambda: [])) == 2:
            break
        time.sleep(0.01)
    else:
        raise AssertionError("webhook refresh never landed")


def test_refresh_library_caches_refreshes_every_client(monkeypatch):
    from unittest.mock import MagicMock

    import radarr_client
    import sonarr_client
    from library_cache import refresh_library_caches

    def client(rows):
        c = MagicMock()
        c.library_cache = LibraryListCache()
        c.get_library_info.return_value = rows
        return c

    default, named, movies = client([{"id": 1}]), client([{"id": 2}]), client([{"id": 3}])
    monkeypatch.setattr(sonarr_client, "get_sonarr_client", lambda name=None: default)
    monkeypatch.setattr(radarr_client, "get_radarr_client", lambda name=None: movies)
    monkeypatch.setattr(sonarr_client, "_clients_cache", {"4K": named})
    monkeypatch.setattr(radarr_client, "_clients_cache", {})
    refresh_library_caches()
    assert default.library_cache.get(lambda: []) == [{"id": 1}]
    assert named.library_cache.get(lambda: []) == [{"id": 2}]
    assert movies.library_cache.get(lambda: []) == [{"id": 3}]
