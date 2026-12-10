"""実際の気象庁の文章の気象情報の一覧と本文を取り、解析できることを確かめる（ネットワークを使う）。"""
import json
import socket
import urllib.request

import pytest
import pytest_socket

from custom_components.jma_weather.area import AREA_URL
from custom_components.jma_weather.const import TEXT_BODY_URL, TEXT_INDEX_URL
import urllib.error

from custom_components.jma_weather.text_parse import body_names, center_of, parse_text_xml, select_rows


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
        return r.read().decode("utf-8")


def test_index_and_bodies_parse():
    rows = json.loads(_get(TEXT_INDEX_URL))
    assert isinstance(rows, list) and rows
    area = json.loads(_get(AREA_URL))
    assert center_of(area, "440000") == "010900"
    picked = {}
    for office in ("440000", "400000", "130000", "016000", "471000"):
        for r in select_rows(rows, office, center_of(area, office)):
            picked.setdefault(r["kind"], r)
    assert picked, "no prefecture/region reports in the last week"
    for kind, r in picked.items():
        p = None
        for name in body_names(r, area):
            try:
                p = parse_text_xml(_get(TEXT_BODY_URL.format(name=name)))
                break
            except urllib.error.HTTPError:
                continue
        assert p is not None, (kind, r["jsonName"])
        assert p["title"] and p["report_datetime"], kind
    assert "region" in picked
