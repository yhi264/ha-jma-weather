"""実際の気象庁のフィードから指定河川洪水予報（VXKO）を取り、解析できることを確かめる（ネットワークを使う）。"""
import re
import socket
import urllib.request

import pytest
import pytest_socket

from custom_components.jma_weather.bosai_feed import parse_feed
from custom_components.jma_weather.const import KOZUI_FEED_LONG_URL
from custom_components.jma_weather.kozui_parse import load_rivers, parse_vxko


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


def test_vxko_from_feed_parses():
    entries = [e for e in parse_feed(_get(KOZUI_FEED_LONG_URL)) if re.match(r"^VXKO\d\d$", e["product"])]
    if not entries:
        pytest.skip("no VXKO in extra_l.xml now")
    for e in entries[:3]:
        r = parse_vxko(_get(e["url"]))
        assert isinstance(r, dict)
        assert r["offices"]
        assert r["river_code"] in load_rivers()
