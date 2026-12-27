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
