"""実際の気象庁の火山の一覧・フィードと台風のフィードを取り、解析できることを確かめる（ネットワークを使う）。"""
import json
import socket
import urllib.request

import pytest
import pytest_socket

from custom_components.jma_weather.bosai_feed import parse_feed
from custom_components.jma_weather.const import (
    PRODUCT_TYPHOON_PROB, TYPHOON_FEED_URLS, TYPHOON_PRODUCTS, VOLCANO_FEED_URL, VOLCANO_LIST_URL,
    VOLCANO_PRODUCTS, VOLCANO_WARNING_URL,
)
from custom_components.jma_weather.typhoon_parse import parse_vpta, parse_vptw
from custom_components.jma_weather.volcano_parse import (
    levels_for, parse_ash, parse_vfvo50, parse_vfvo56, parse_vfvo70, volcano_points,
)

PARSERS = {"VFVO50": parse_vfvo50, "VFVO53": parse_ash, "VFVO54": parse_ash, "VFVO55": parse_ash,
           "VFVO56": parse_vfvo56, "VFVO70": parse_vfvo70}


@pytest.fixture(autouse=True)
def real_network():
    """HA の試験の仕組みが止めているソケットを、この試験の間だけ戻す（test_bosai_live と同じ手順）。"""
    saved = (socket.socket, socket.socket.connect, socket.getaddrinfo)
    socket.socket = pytest_socket._true_socket
    socket.socket.connect = pytest_socket._true_connect
    pytest_socket.enable_socket()
    try:
        from pytest_homeassistant_custom_component import plugins as _ha_plugins
        socket.getaddrinfo = _ha_plugins._real_getaddrinfo
    except (ImportError, AttributeError):
        pass
    yield
    socket.socket, socket.socket.connect, socket.getaddrinfo = saved


def _get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode("utf-8")


def test_volcano_lists_and_feed_parse():
    warn = json.loads(_get(VOLCANO_WARNING_URL))
    assert isinstance(warn, list)
    points = volcano_points(json.loads(_get(VOLCANO_LIST_URL)))
    assert len(points) > 100
    r = levels_for(warn, "4620100", (31.560, 130.558), points)  # 鹿児島市（桜島）
    assert isinstance(r["level"], int)
    entries = [e for e in parse_feed(_get(VOLCANO_FEED_URL)) if e["product"] in VOLCANO_PRODUCTS]
    for e in entries[:5]:
        PARSERS[e["product"]](_get(e["url"]))


def test_typhoon_feeds_parse():
    for url in TYPHOON_FEED_URLS:
        entries = parse_feed(_get(url))
        for e in [x for x in entries if x["product"] in TYPHOON_PRODUCTS][:2]:
            assert parse_vptw(_get(e["url"]))["event_id"]
        for e in [x for x in entries if x["product"] == PRODUCT_TYPHOON_PROB][:1]:
            assert parse_vpta(_get(e["url"]))["event_id"]
