"""アメダスの解析（amedas_parse）の試験。材料は 2026-12-09〜10 の実物。"""
import datetime as dt
import json
import pathlib

import pytest

from custom_components.jma_weather.amedas_parse import (
    block_name, default_station, distance_km, fill_candidates, has_element,
    parse_point, rain_step, station_choices, station_latlon, weather_name, wind_dir,
)

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))


def _load(name):
    return json.loads((FX / name).read_text())


@pytest.fixture
def table():
    return _load("amedastable_min.json")


@pytest.fixture
def forecast_area():
    return _load("forecast_area_min.json")


@pytest.fixture
def p83216_00():
    return _load("amedas_83216_00.json")


@pytest.fixture
def p83216_21():
    return _load("amedas_83216_21.json")


@pytest.fixture
def p85106_00():
    return _load("amedas_85106_00.json")


def test_station_latlon_and_distance(table):
    a = station_latlon(table["82306"])
    f = station_latlon(table["82182"])
    assert 30 < distance_km(a, f) < 45


def test_has_element(table):
    assert has_element(table["82306"], "humidity")
    assert not has_element(table["82306"], "pressure")


def test_default_station(forecast_area):
    assert default_station(forecast_area, "440000", "440010") == "83216"
    with pytest.raises(ValueError):
        default_station(forecast_area, "440000", "999999")
    with pytest.raises(ValueError):
        default_station(forecast_area, "999999", "440010")


def test_station_choices_sorted_by_kana(table):
    ch = station_choices(table, "82")
    expected = sorted((c for c in table if c.startswith("82")), key=lambda c: table[c]["knName"])
    assert [c for c, _ in ch] == expected
    label = dict(ch)["82306"]
    assert label.startswith("久留米 — ")
    assert "湿度" in label and "気圧" not in label


def test_fill_candidates_self_first(table):
    assert fill_candidates(table, "82306", "temp")[0] == ("82306", 0.0)


def test_fill_candidates_pressure_neighbor(table):
    c = fill_candidates(table, "82306", "pressure")
    # 選んだ観測所は表の elems によらず先頭（取れた JSON にキーが無ければ次へ）
    assert c[0] == ("82306", 0.0)
    rest = c[1:]
    assert rest and all(km <= 60 for _, km in rest)
    assert "82182" in [x for x, _ in rest]
    assert [km for _, km in rest] == sorted(km for _, km in rest)


def test_fill_candidates_out_of_range_empty(table):
    # 44132（東京）の近くに 82/83/85 の観測所は無い
    assert [x for x, _ in fill_candidates(table, "44132", "snow") if x != "44132"] == []


def test_block_name():
    assert block_name(dt.datetime(2026, 12, 10, 0, 50, tzinfo=JST)) == "20261210_00"
    assert block_name(dt.datetime(2026, 12, 9, 23, 30, tzinfo=JST)) == "20261209_21"
    # UTC で渡しても日本時間で決める
    assert block_name(dt.datetime(2026, 12, 9, 15, 50, tzinfo=dt.timezone.utc)) == "20261210_00"


def test_parse_point_latest_and_utc_times(p83216_00):
    p = parse_point(p83216_00)
    assert p["observed_at"] == dt.datetime(2026, 12, 10, 0, 50, tzinfo=JST)
    assert p["times"]["maxTemp"] == dt.datetime(2026, 12, 10, 0, 50, tzinfo=JST)  # {15,50} UTC
    assert p["values"]["temp"] is not None
    assert "maxTempTime" not in p["values"]
    assert "prefNumber" not in p["values"]


def test_parse_point_previous_day_utc_time(p83216_21):
    p = parse_point(p83216_21)
    # 最高 19.9℃ は {1, 54} UTC = 日本時間 10:54
    assert p["times"]["maxTemp"] == dt.datetime(2026, 12, 9, 10, 54, tzinfo=JST)


def test_parse_point_carries_hourly_keys(p83216_21):
    p = parse_point(p83216_21)  # 最新 23:30 には snow が無い
    assert p["observed_at"] == dt.datetime(2026, 12, 9, 23, 30, tzinfo=JST)
    assert p["values"]["snow"] == 0


def test_parse_point_rain_only_station(p85106_00):
    p = parse_point(p85106_00)
    assert "temp" not in p["values"]
    assert p["times"]["maxTemp"] is None
    assert "precipitation10m" in p["values"]


def test_parse_point_quality():
    raw = {"20261210001000": {"temp": [5.0, 1], "humidity": [None, 5], "wind": [1.0, 0]}}
    p = parse_point(raw)
    assert p["values"]["temp"] == 5.0 and p["values"]["humidity"] is None
    assert p["quality"] == {"temp": 1, "humidity": 5}


def test_parse_point_empty():
    assert parse_point({}) is None


def test_weather_name():
    assert weather_name(0) == "晴"
    assert weather_name(9) == "みぞれ"
    assert weather_name(10) == "雪"
    assert weather_name(16) == "雷"
    # 30 (unknown weather), 31 (missing) and numbers not in the table
    assert weather_name(30) is None and weather_name(31) is None and weather_name(99) is None
    assert weather_name(None) is None


def test_parse_point_hourly_times():
    raw = {
        "20261226180000": {"weather": [10, 0], "snow": [0, 0], "temp": [1.8, 0]},
        "20261226181000": {"temp": [1.7, 0]},
    }
    p = parse_point(raw)
    assert p["values"]["weather"] == 10
    assert p["hourly_at"]["weather"] == dt.datetime(2026, 12, 26, 18, 0, tzinfo=JST)


def test_wind_dir():
    assert wind_dir(0) == ("静穏", None)
    assert wind_dir(16) == ("北", 0.0)
    assert wind_dir(4) == ("東", 90.0)
    assert wind_dir(1) == ("北北東", 22.5)
    assert wind_dir(None) == (None, None)


def test_parse_point_midnight_record_drops_yesterdays_extremes(p83216_00):
    # 0:00 の観測は前日の 24:00。今日の最高・最低・最大瞬間風速は前日のものなので出さない
    raw = {"20261210000000": p83216_00["20261210000000"]}
    p = parse_point(raw)
    assert p["values"].get("maxTemp") is None and p["values"].get("minTemp") is None
    assert p["values"].get("gust") is None
    assert p["times"] == {"maxTemp": None, "minTemp": None, "gust": None}
    assert p["values"]["temp"] is not None


def test_parse_point_hourly_null_carries_previous():
    raw = {
        "20261210030000": {"snow": [3, 0], "temp": [1.0, 0]},
        "20261210031000": {"snow": [None, 5], "temp": [1.1, 0]},
        "20261210032000": {"temp": [1.2, 0]},
    }
    assert parse_point(raw)["values"]["snow"] == 3


@pytest.mark.parametrize("prev,p10,p1h,exp", [
    (False, None, 0.5, (False, None)),
    (True, 0.0, None, (True, None)),
    (None, None, 0.5, (True, None)),
    (False, 0.5, 0.5, (True, "rain_start")),
    (True, 0.0, 0.5, (True, None)),
    (True, 0.0, 0.0, (False, "rain_stop")),
    (None, 0.5, 0.5, (True, None)),
    (True, None, None, (True, None)),
    (False, 0.0, 0.0, (False, None)),
])
def test_rain_step(prev, p10, p1h, exp):
    assert rain_step(prev, p10, p1h) == exp
