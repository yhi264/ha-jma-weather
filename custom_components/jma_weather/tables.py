"""全地点で共有する表（地域の表・アメダスの観測所の表）。起動ごとに 1 回だけ引く。"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN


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
