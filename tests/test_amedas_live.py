"""実際の気象庁のアメダスを取り、解析できることを確かめる（ネットワークを使う）。"""
import datetime as dt
import json
import socket
import urllib.request

import pytest
import pytest_socket

from custom_components.jma_weather.amedas_parse import (
    ELEMENTS, block_name, default_station, fill_candidates, parse_point,
)
from custom_components.jma_weather.const import (
    AMEDAS_LATEST_URL, AMEDAS_POINT_URL, AMEDAS_TABLE_URL, FORECAST_AREA_URL,
)

JST = dt.timezone(dt.timedelta(hours=9))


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


def _text(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read().decode("utf-8")


def test_live_table():
    table = _get(AMEDAS_TABLE_URL)
    assert len(table) > 1000
    assert all(len(v["elems"]) == 8 for v in table.values())
    fa = _get(FORECAST_AREA_URL)
    assert default_station(fa, "130000", "130010") == "44132"
    for e in ELEMENTS:
        assert fill_candidates(table, "44132", e)[0] == ("44132", 0.0)


def test_live_point_tokyo():
    latest = dt.datetime.fromisoformat(_text(AMEDAS_LATEST_URL).strip())
    assert dt.datetime.now(JST) - latest < dt.timedelta(hours=1)
    p = None
    for t in (latest, latest - dt.timedelta(hours=3)):
        try:
            p = parse_point(_get(AMEDAS_POINT_URL.format(code="44132", block=block_name(t))))
        except Exception:  # noqa: BLE001
            continue
        if p:
            break
    assert p is not None
    assert latest - p["observed_at"] < dt.timedelta(hours=1)
    assert p["values"].get("temp") is not None
    assert "precipitation10m" in p["values"]
