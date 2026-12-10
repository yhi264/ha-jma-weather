"""ナウキャストの解析（nowcast_parse）の試験。色は 2026-12-10 に実物と凡例で確かめたもの。"""
import datetime as dt
import json
import pathlib

from custom_components.jma_weather.amedas_parse import resolve_station
from custom_components.jma_weather.nowcast_parse import (
    RAIN_COLORS, THUNDER_COLORS, EventGate, classify, n3_times, parse_time, rain_times,
    summarize, tile_pixel,
)

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
BASE = dt.datetime(2026, 12, 10, 9, 0, tzinfo=JST)


def _load(name):
    return json.loads((FX / name).read_text())


def _m(minutes):
    return BASE + dt.timedelta(minutes=minutes)


def test_tile_pixel_known():
    assert tile_pixel(33.578, 128.408, 6) == (54, 25, 211, 168)
    x, y, px, py = tile_pixel(35.6895, 139.6917, 10)
    assert 0 <= x < 1024 and 0 <= y < 1024 and 0 <= px < 256 and 0 <= py < 256


def test_classify_rain():
    assert classify((33, 140, 255, 255), RAIN_COLORS) == (5.0, "5–10")
    assert classify((242, 242, 255, 255), RAIN_COLORS) == (0.1, "0–1")
    assert classify((255, 255, 255, 0), RAIN_COLORS) == (0.0, "0")
    assert classify((250, 245, 0, 255), RAIN_COLORS)[0] == 20.0


def test_classify_near_color():
    assert classify((255, 245, 0, 255), THUNDER_COLORS) == 1
    assert classify((254, 171, 1, 255), THUNDER_COLORS) == 2
    assert classify((0, 0, 0, 0), THUNDER_COLORS) == 0


def test_classify_far_color():
    assert classify((0, 128, 0, 255), THUNDER_COLORS) is None


def test_parse_time_is_jst():
    t = parse_time("20261210000000")
    assert t == dt.datetime(2026, 12, 10, 9, 0, tzinfo=JST)
    assert t.utcoffset() == dt.timedelta(hours=9)


def _n1(*hhmm):
    return [{"basetime": f"20261209{h}00", "validtime": f"20261209{h}00",
             "elements": ["hrpns", "hrpns_nd"]} for h in hhmm]


def _n2(base_hhmm):
    b = dt.datetime.strptime(f"20261209{base_hhmm}", "%Y%m%d%H%M")
    return [{"basetime": b.strftime("%Y%m%d%H%M%S"),
             "validtime": (b + dt.timedelta(minutes=5 * k)).strftime("%Y%m%d%H%M%S"),
             "elements": ["hrpns", "hrpns_nd"]} for k in range(12, 0, -1)]


def test_rain_times_aligns_to_n2():
    got = rain_times(_n1("2220", "2215", "2210"), _n2("2215"))
    assert got is not None
    base, valids = got
    assert base == "20261209221500"
    assert valids[0] == "20261209221500"
    assert len(valids) == 13
    assert valids[1] == "20261209222000" and valids[-1] == "20261209231500"


def test_rain_times_missing_now():
    assert rain_times(_n1("2220", "2210"), _n2("2215")) is None


def test_n3_times_skips_liden():
    rows = [{"basetime": "20261210001500", "validtime": "20261210001500", "elements": ["liden"]}]
    for k in range(6, -1, -1):
        v = dt.datetime(2026, 12, 10, 0, 10) + dt.timedelta(minutes=10 * k)
        rows.append({"basetime": "20261210001000", "validtime": v.strftime("%Y%m%d%H%M%S"),
                     "elements": ["thns", "thns_nd", "trns", "trns_nd"]})
    rows.append({"basetime": "20261210000000", "validtime": "20261210000000",
                 "elements": ["thns", "thns_nd", "trns", "trns_nd", "liden"]})
    base, valids = n3_times(rows)
    assert base == "20261210001000"
    assert valids[0] == "20261210001000" and len(valids) == 7
    assert valids == sorted(valids)


def test_summarize_start_in():
    s = summarize(BASE, [(_m(0), 0.0), (_m(15), 1.0), (_m(30), 5.0), (_m(45), 0.0)], 1.0)
    assert s["now"] == 0.0 and s["start_in"] == 15 and s["max"] == 5.0
    assert s["max_at"] == _m(30) and s["any"] is True and s["complete"] is True


def test_summarize_threshold_zero():
    series = [(_m(0), 0.1), (_m(5), 0.1), (_m(10), 1.0)]
    assert summarize(BASE, series, 0.0)["start_in"] == 0
    assert summarize(BASE, series, 1.0)["start_in"] == 10


def test_summarize_nothing():
    s = summarize(BASE, [(_m(0), 0.0), (_m(5), 0.0)], 1.0)
    assert s["start_in"] is None and s["any"] is False and s["max"] == 0.0


def test_summarize_none_steps():
    s = summarize(BASE, [(_m(0), 0.0), (_m(5), None), (_m(10), 5.0)], 1.0)
    assert s["start_in"] == 10 and s["max"] == 5.0 and s["complete"] is False


def test_gate_once_and_flap():
    g = EventGate()
    assert g.step(True, _m(0), True) is True
    assert g.step(False, _m(5), True) is False
    assert g.step(True, _m(10), True) is False
    assert g.step(False, _m(15), True) is False
    assert g.step(False, _m(30), True) is False  # 15 分たって戻る
    assert g.step(True, _m(35), True) is True


def test_gate_not_allowed():
    g = EventGate()
    assert g.step(True, _m(0), False) is False
    assert g.step(True, _m(5), True) is False


def test_resolve_station():
    table, fa = _load("amedastable_min.json"), _load("forecast_area_min.json")
    assert resolve_station(table, fa, "440000", "440010", "auto") == "83216"
    assert resolve_station(table, fa, "440000", "440010", "82261") == "82261"
    assert resolve_station(table, fa, "440000", "440010", "99999") == "83216"
