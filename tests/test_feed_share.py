"""Atom フィードの共有（取得・解析を地点と種類の間で 1 回にする）の試験。"""
from unittest.mock import patch

import pytest

from custom_components.jma_weather import coordinator as coord_mod
from custom_components.jma_weather.const import DOMAIN
from custom_components.jma_weather.coordinator import (
    JmaBosaiFeedCoordinator,
    JmaKozuiCoordinator,
    _feed_entries,
)

from kozui_fake import SHORT, KozuiFake

URL = "https://www.data.jma.go.jp/developer/xml/feed/extra.xml"


def _counter():
    calls = []

    async def fetch(url):
        calls.append(url)
        return "<feed/>"

    return fetch, calls


async def test_feed_entries_shared_and_parsed_once(hass):
    fetch, calls = _counter()
    parsed = []

    def parse(text):
        parsed.append(text)
        return [{"url": "u", "product": "P", "updated": ""}]

    with patch.object(coord_mod, "parse_feed", parse):
        a = await _feed_entries(hass, None, URL, 60.0, fetch)
        b = await _feed_entries(hass, None, URL, 60.0, fetch)
        assert a is b
        assert len(calls) == 1 and len(parsed) == 1
        await _feed_entries(hass, None, URL, 0.0, fetch)
        await _feed_entries(hass, None, URL, 0.0, fetch)
    assert len(calls) == 3 and len(parsed) == 3


async def test_feed_entries_failure_not_cached(hass):
    state = {"n": 0}

    async def fetch(url):
        state["n"] += 1
        if state["n"] == 1:
            raise OSError("down")
        return "<feed/>"

    with pytest.raises(OSError):
        await _feed_entries(hass, None, URL, 60.0, fetch)
    assert await _feed_entries(hass, None, URL, 60.0, fetch) == []
    assert state["n"] == 2


async def test_bosai_and_kozui_share_extra(hass):
    fake = KozuiFake()
    bos = JmaBosaiFeedCoordinator(hass, session=None, office_code="440000", class20_code="4420100", scan_interval=300)
    koz = JmaKozuiCoordinator(hass, None, "440000", "4420100", "試験市", [])
    for c in (bos, koz):
        c._fetch_text = fake.text
        c._feed_ttl = 60.0
    await bos.async_refresh()
    await koz.async_refresh()
    assert fake.calls.count(SHORT) == 1
    assert DOMAIN in hass.data
