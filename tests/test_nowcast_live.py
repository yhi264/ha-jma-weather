"""実際の気象庁のナウキャストを取り、時刻の一覧とタイルを読めることを確かめる（ネットワークを使う）。"""
import io
import json
import socket
import urllib.request

import pytest
import pytest_socket
from PIL import Image

from custom_components.jma_weather.const import NOWCAST_TILE_URL, NOWCAST_TIMES_URL
from custom_components.jma_weather.nowcast_parse import (
    RAIN_COLORS, classify, n3_times, rain_times, tile_pixel,
)

TOKYO = (35.6895, 139.6917)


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
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def test_times_resolve():
    n1, n2, n3 = (_get(NOWCAST_TIMES_URL.format(k)) for k in ("N1", "N2", "N3"))
    rt = rain_times(n1, n2)
    assert rt is not None and len(rt[1]) == 13
    tt = n3_times(n3)
    assert tt is not None and len(tt[1]) == 7


def test_rain_tile_colours_known():
    n1, n2 = (_get(NOWCAST_TIMES_URL.format(k)) for k in ("N1", "N2"))
    base, _ = rain_times(n1, n2)
    x, y, _, _ = tile_pixel(*TOKYO, 10)
    url = NOWCAST_TILE_URL.format(base=base, valid=base, element="hrpns", z=10, x=x, y=y)
    with urllib.request.urlopen(url, timeout=30) as r:
        im = Image.open(io.BytesIO(r.read())).convert("RGBA")
    assert im.size == (256, 256)
    for _, rgba in im.getcolors(65536):
        assert classify(rgba, RAIN_COLORS) is not None, rgba
