"""全地点で共有する表（tables）の試験。"""
import asyncio

import pytest

from custom_components.jma_weather.tables import async_get_table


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
