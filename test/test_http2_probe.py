from __future__ import annotations

import threading
from unittest import mock

import pytest

from urllib3.http2.probe import _HTTP2ProbeCache


def test_waiter_releases_lock_when_probe_result_is_available() -> None:
    cache = _HTTP2ProbeCache()
    key = ("example.test", 443)
    key_lock = mock.MagicMock()

    def acquire() -> bool:
        cache._cache_values[key] = False
        return True

    key_lock.acquire.side_effect = acquire
    cache._cache_locks[key] = key_lock
    cache._cache_values[key] = None

    assert cache.acquire_and_get(*key) is False
    key_lock.release.assert_called_once_with()


def test_concurrent_probe_and_read_different_origins() -> None:
    cache = _HTTP2ProbeCache()
    barrier = threading.Barrier(3)
    results: list[bool | None] = []
    results_lock = threading.Lock()

    def probe_a() -> None:
        val = cache.acquire_and_get("a.example", 443)
        barrier.wait()
        if val is None:
            cache.set_and_release("a.example", 443, True)

    def read_a() -> None:
        barrier.wait()
        val = cache.acquire_and_get("a.example", 443)
        with results_lock:
            results.append(val)

    def probe_b() -> None:
        barrier.wait()
        val = cache.acquire_and_get("b.example", 443)
        if val is None:
            cache.set_and_release("b.example", 443, False)

    threads = [
        threading.Thread(target=probe_a),
        threading.Thread(target=read_a),
        threading.Thread(target=probe_b),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results == [True]
    assert cache._values() == {("a.example", 443): True, ("b.example", 443): False}


def test_set_and_release_releases_lock_on_error() -> None:
    cache = _HTTP2ProbeCache()
    key = ("example.test", 443)
    assert cache.acquire_and_get(*key) is None
    cache.set_and_release(*key, True)

    key_lock = cache._cache_locks[key]
    key_lock.acquire()
    with pytest.raises(ValueError, match="Cannot reset HTTP/2 support"):
        cache.set_and_release(*key, None)
    # Lock held by the caller must have been released even on ValueError.
    assert not key_lock._is_owned()  # type: ignore[attr-defined]
