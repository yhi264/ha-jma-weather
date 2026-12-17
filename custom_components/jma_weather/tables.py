"""全地点で共有する表（地域の表・アメダスの観測所の表）とナウキャストのタイル。"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, KIKIKURU_SCAN_INTERVAL
from .kikikuru_parse import geojson_lines


async def async_get_table(
    hass: HomeAssistant, url: str, fetch: Callable[[str], Awaitable[Any]]
) -> Any:
    """url の表を返す。手元に無ければ fetch で引いて置く。失敗は置かずに呼び手へ投げる。"""
    store = hass.data.setdefault(DOMAIN, {}).setdefault("tables", {})
    locks = hass.data[DOMAIN].setdefault("table_locks", {})
    if url in store:
        return store[url]
    lock = locks.setdefault(url, asyncio.Lock())
    async with lock:
        if url in store:
            return store[url]
        data = await fetch(url)
        store[url] = data
        return data


TILE_TTL = 600.0
TILE_MISSING_TTL = 60.0  # 404 is kept briefly: the time lists may appear before the tiles


def _ttl(data: bytes | None) -> float:
    return TILE_TTL if data is not None else TILE_MISSING_TTL


async def async_get_expiring(
    hass: HomeAssistant,
    store: str,
    key: str,
    fetch: Callable[[str], Awaitable[Any]],
    ttl: Callable[[Any], float],
) -> Any:
    """key の中身を ttl(中身) 秒だけ地点の間で共有する。失敗は置かず、その鍵の lock も外す。古いものは取得のたびに刈る。"""
    items = hass.data.setdefault(DOMAIN, {}).setdefault(store, {})
    locks = hass.data[DOMAIN].setdefault(f"{store.removesuffix('s')}_locks", {})
    now = time.monotonic()
    hit = items.get(key)
    if hit is not None and now - hit[1] < ttl(hit[0]):
        return hit[0]
    lock = locks.setdefault(key, asyncio.Lock())
    async with lock:
        now = time.monotonic()
        hit = items.get(key)
        if hit is not None and now - hit[1] < ttl(hit[0]):
            return hit[0]
        try:
            data = await fetch(key)
        except BaseException:
            locks.pop(key, None)
            raise
        for old in [k for k, (d, t) in items.items() if now - t >= ttl(d)]:
            items.pop(old, None)
            locks.pop(old, None)
        items[key] = (data, now)
        return data


async def async_get_tile(
    hass: HomeAssistant, url: str, fetch: Callable[[str], Awaitable[bytes | None]]
) -> bytes | None:
    """url のタイルを返す。10 分は手元に置き、地点をまたいで 1 回だけ引く。None（404）は 1 分だけ置く。"""
    return await async_get_expiring(hass, "tiles", url, fetch, _ttl)


async def async_get_river(
    hass: HomeAssistant, url: str, fetch: Callable[[str], Awaitable[Any]]
) -> Any:
    """指定河川洪水予報の全国の GeoJSON を、geojson_lines で解いた形で地点の間で共有する。次の基準時刻が来たら刈る。"""
    async def _fetch(u: str) -> Any:
        return geojson_lines(await fetch(u))

    return await async_get_expiring(hass, "river", url, _fetch, lambda _: KIKIKURU_SCAN_INTERVAL)


async def async_get_fresh(
    hass: HomeAssistant, url: str, fetch: Callable[[str], Awaitable[Any]], ttl: float
) -> Any:
    """url の中身を ttl 秒だけ地点の間で共有する（一覧のように変わるもの）。失敗は置かない。"""
    store = hass.data.setdefault(DOMAIN, {}).setdefault("fresh", {})
    locks = hass.data[DOMAIN].setdefault("fresh_locks", {})
    hit = store.get(url)
    if hit is not None and time.monotonic() - hit[1] < ttl:
        return hit[0]
    lock = locks.setdefault(url, asyncio.Lock())
    async with lock:
        hit = store.get(url)
        if hit is not None and time.monotonic() - hit[1] < ttl:
            return hit[0]
        data = await fetch(url)
        store[url] = (data, time.monotonic())
        return data
