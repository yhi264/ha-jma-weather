"""全地点で共有する表（tables）の試験。"""
import asyncio

import pytest

from unittest.mock import patch

from custom_components.jma_weather.tables import async_get_table, async_get_tile


async def test_cached_once(hass):
    calls = []

    async def fetch(url):
        calls.append(url)
        return {"a": 1}

    assert await async_get_table(hass, "u", fetch) == {"a": 1}
    assert await async_get_table(hass, "u", fetch) == {"a": 1}
    assert calls == ["u"]


async def test_concurrent_calls_fetch_once(hass):
    calls = []

    async def fetch(url):
        calls.append(url)
        await asyncio.sleep(0)
        return {"a": 1}

    r = await asyncio.gather(*(async_get_table(hass, "u", fetch) for _ in range(3)))
    assert r == [{"a": 1}] * 3
    assert calls == ["u"]


async def test_failure_not_cached(hass):
    n = {"i": 0}

    async def fetch(url):
        n["i"] += 1
        if n["i"] == 1:
            raise OSError("x")
        return {"ok": True}

    with pytest.raises(OSError):
        await async_get_table(hass, "u", fetch)
    assert await async_get_table(hass, "u", fetch) == {"ok": True}


def _counting(result=b"png", exc=None):
    calls = []

    async def fetch(url):
        calls.append(url)
        if exc is not None:
            raise exc
        return result

    return fetch, calls


async def test_tile_cached_once(hass):
    fetch, calls = _counting()
    assert await async_get_tile(hass, "t", fetch) == b"png"
    assert await async_get_tile(hass, "t", fetch) == b"png"
    assert calls == ["t"]


async def test_tile_none_cached(hass):
    fetch, calls = _counting(result=None)
    assert await async_get_tile(hass, "t", fetch) is None
    assert await async_get_tile(hass, "t", fetch) is None
    assert calls == ["t"]


async def test_tile_error_not_cached(hass):
    fetch, calls = _counting(exc=RuntimeError("x"))
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await async_get_tile(hass, "t", fetch)
    assert calls == ["t", "t"]


async def test_tile_expires(hass):
    fetch, calls = _counting()
    with patch("custom_components.jma_weather.tables.time.monotonic", return_value=1000.0):
        await async_get_tile(hass, "t", fetch)
    with patch("custom_components.jma_weather.tables.time.monotonic", return_value=1000.0 + 11 * 60):
        await async_get_tile(hass, "t", fetch)
    assert calls == ["t", "t"]


async def test_tile_none_cached_briefly(hass):
    """404 は短くだけ置く（一覧がタイルより先に出たときに取り直せるように）。"""
    fetch, calls = _counting(result=None)
    with patch("custom_components.jma_weather.tables.time.monotonic", return_value=1000.0):
        await async_get_tile(hass, "t", fetch)
    with patch("custom_components.jma_weather.tables.time.monotonic", return_value=1061.0):
        await async_get_tile(hass, "t", fetch)
    assert calls == ["t", "t"]


async def test_fresh_shared_within_ttl(hass):
    from custom_components.jma_weather.tables import async_get_fresh
    calls = []

    async def fetch(url):
        calls.append(url)
        return len(calls)

    assert await async_get_fresh(hass, "u", fetch, 60.0) == 1
    assert await async_get_fresh(hass, "u", fetch, 60.0) == 1
    assert await async_get_fresh(hass, "u", fetch, 0.0) == 2
    assert len(calls) == 2


async def test_fresh_failure_not_stored(hass):
    import pytest
    from custom_components.jma_weather.tables import async_get_fresh

    async def boom(url):
        raise OSError("down")

    with pytest.raises(OSError):
        await async_get_fresh(hass, "v", boom, 60.0)

    async def ok(url):
        return "x"

    assert await async_get_fresh(hass, "v", ok, 60.0) == "x"


async def test_tile_error_lock_released(hass):
    from custom_components.jma_weather.const import DOMAIN
    fetch, _ = _counting(exc=OSError("x"))
    with pytest.raises(OSError):
        await async_get_tile(hass, "u", fetch)
    assert "u" not in hass.data[DOMAIN]["tile_locks"]
    fetch2, calls2 = _counting()
    assert await async_get_tile(hass, "u", fetch2) == b"png"
    assert calls2 == ["u"]


async def test_expiring_prunes_old_keys(hass):
    from custom_components.jma_weather.const import DOMAIN
    from custom_components.jma_weather.tables import async_get_expiring
    fetch, _ = _counting()
    with patch("custom_components.jma_weather.tables.time.monotonic", return_value=1000.0):
        await async_get_expiring(hass, "tiles", "A", fetch, lambda d: 10.0)
    with patch("custom_components.jma_weather.tables.time.monotonic", return_value=1011.0):
        await async_get_expiring(hass, "tiles", "B", fetch, lambda d: 10.0)
    assert set(hass.data[DOMAIN]["tiles"]) == {"B"}
    assert set(hass.data[DOMAIN]["tile_locks"]) == {"B"}
