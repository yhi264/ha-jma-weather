"""実際の気象庁のキキクルを取り、時刻の一覧・タイル・ベクトル・GeoJSON を読めることを確かめる（ネットワークを使う）。"""
import io
import json
import socket
import urllib.request

import pytest
import pytest_socket
from PIL import Image

import gzip
import urllib.error

from custom_components.jma_weather.const import KIKIKURU_DATA_URL, KIKIKURU_TIMES_URL, KIKIKURU_ZOOM
from custom_components.jma_weather.kikikuru_parse import (
    RISK_COLORS, decode_mvt, geojson_lines, risk_time, tiles_for_radius,
)
from custom_components.jma_weather.nowcast_parse import classify, tile_pixel

OITA = (33.2382, 131.6126)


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



def _raw(url):
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
            if r.headers.get("Content-Encoding") == "gzip" or data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            return data
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _base():
    t = risk_time(json.loads(_raw(KIKIKURU_TIMES_URL)))
    assert t is not None
    return lambda el: KIKIKURU_DATA_URL.format(base=t[0], member=t[1], valid=t[2], element=el)


def test_land_inund_tiles_classify():
    url = _base()
    x, y, px, py = tile_pixel(*OITA, KIKIKURU_ZOOM)
    for el in ("land", "inund"):
        data = _raw(url(el) + f"{KIKIKURU_ZOOM}/{x}/{y}.png")
        assert data is not None, el
        with Image.open(io.BytesIO(data)) as im:
            rgba = im.convert("RGBA").getpixel((px, py))
        assert classify(rgba, RISK_COLORS) is not None, (el, rgba)


def test_flood_vector_decodes():
    url = _base()
    tiles = tiles_for_radius(*OITA, 10.0, KIKIKURU_ZOOM)
    first = _raw(url("flood") + f"{KIKIKURU_ZOOM}/{tiles[0][0]}/{tiles[0][1]}.pbf")
    assert first is not None
    for props, _parts in decode_mvt(first, "flood"):
        assert "level" in props


def test_designated_river_geojson():
    url = _base()
    for el in ("designated_river", "designated_river_nation"):
        doc = json.loads(_raw(url(el) + "data.geojson"))
        assert doc.get("type") == "FeatureCollection"
        for props, pts in geojson_lines(doc):
            assert pts and "level" in props
