"""実際の気象庁の予報 JSON を取り、解析できることを確かめる（ネットワークを使う）。"""
import datetime as dt
import json
import socket
import urllib.request

import pytest
import pytest_socket

from custom_components.jma_weather.const import (
    FORECAST_AREA_URL, FORECAST_URL, OVERVIEW_URL, WEEK_AREA_URL,
)
from custom_components.jma_weather.forecast_parse import (
    day_for, parse_forecast, parse_overview, resolve_areas,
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


@pytest.mark.parametrize("office,class10", [("130000", "130010"), ("440000", "440010"),
                                            ("440000", "440020"), ("471000", "471020")])
def test_live_forecast(office, class10):
    areas = resolve_areas(_get(FORECAST_AREA_URL), _get(WEEK_AREA_URL), office, class10)
    d = parse_forecast(_get(FORECAST_URL.format(office=office)), areas)
    today = dt.datetime.now(JST).date()
    assert d["report_datetime"]
    assert day_for(d["days"], today, 1) is not None  # 明日はいつでもある
    assert day_for(d["days"], today, 1)["condition"]
    assert any(x["source"] == "week" for x in d["days"])
    assert d["pop_slots"]
    o = parse_overview(_get(OVERVIEW_URL.format(office=office)))
    assert o["report_datetime"] and o["text"]
