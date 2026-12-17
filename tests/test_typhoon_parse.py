"""台風の電文の解析と暴風域の判定（見本 10_04_*・76_01_01 を固定データに）。"""
import datetime as dt
import pathlib

from custom_components.jma_weather.typhoon_parse import (
    distance_km,
    in_storm,
    is_ended,
    is_typhoon,
    parse_vpta,
    parse_vptw,
    prob_for,
    radius_toward,
    warning_area_eta,
)

FIX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))


def _read(name):
    return (FIX / name).read_text(encoding="utf-8")


def test_parse_vptw_storm():
    tc = parse_vptw(_read("vptw60_storm.xml"))
    assert tc["event_id"] == "TC1725"
    assert tc["info_type"] == "発表"
    assert tc["number"] == "1718"
    assert tc["name"] == "TALIM"
    assert tc["name_kana"] == "タリム"
    assert tc["typhoon_class"] == "台風(TY)"
    assert tc["analysis_time"] == dt.datetime(2017, 9, 13, 21, 0, tzinfo=JST)
    assert tc["center"] == (25.5, 125.5)
    assert tc["pressure"] == 950
    assert tc["max_wind"] == 45
    assert tc["location"] == "宮古島の北約80km"
    assert tc["storm"] == [{"direction": "全域", "radius_km": 150.0}]
    assert tc["report_datetime"] == "2017-09-13T21:45:00+09:00"
    fc = tc["forecasts"]
    assert len(fc) == 12  # 3〜120 時間後（推定は含めない）
    assert fc[0]["time"] == dt.datetime(2017, 9, 14, 0, 0, tzinfo=JST)
    assert fc[0]["center"] == (25.7, 125.1)
    assert fc[0]["warning"] == [{"direction": "全域", "radius_km": 190.0}]
    assert fc[-1]["warning"] is None  # 120 時間後は暴風警戒域なし


def test_parse_vptw_td_and_ended():
    td = parse_vptw(_read("vptw_td.xml"))
    assert td["remark"] == "台風発生予想"
    assert is_typhoon(td) is False
    ts = parse_vptw(_read("vptw_ts.xml"))
    assert ts["event_id"] == td["event_id"]
    assert is_typhoon(ts) is True
    end = parse_vptw(_read("vptw_ended.xml"))
    now = dt.datetime(2017, 9, 18, 12, 0, tzinfo=JST)
    assert is_ended(end, now) is True
    assert is_typhoon(end) is False


def test_is_ended_by_age():
    tc = parse_vptw(_read("vptw60_storm.xml"))
    rep = dt.datetime(2017, 9, 13, 21, 45, tzinfo=JST)
    assert is_ended(tc, rep + dt.timedelta(hours=11)) is False
    assert is_ended(tc, rep + dt.timedelta(hours=13)) is True
    assert is_ended({**tc, "info_type": "取消"}, rep) is True
    assert is_ended({**tc, "remark": "台風発生の可能性が小さくなった"}, rep) is True


def test_radius_toward():
    assert radius_toward([{"direction": "全域", "radius_km": 200.0}], 123.0) == 200.0
    axes = [{"direction": "北東", "radius_km": 300.0}, {"direction": "南西", "radius_km": 150.0}]
    assert radius_toward(axes, 45.0) == 300.0
    assert radius_toward(axes, 225.0) == 150.0
    assert radius_toward(axes, 90.0) == 300.0  # 東の軸なし → 最大（安全側）
    assert radius_toward([], 0.0) == 0.0


def test_in_storm():
    tc = {"center": (30.0, 130.0), "storm": [{"direction": "全域", "radius_km": 200.0}]}
    east_100km = (30.0, 130.0 + 100 / (111.32 * 0.866))
    assert 95 < distance_km(tc, east_100km) < 105
    assert in_storm(tc, east_100km) is True
    assert in_storm({**tc, "storm": [{"direction": "全域", "radius_km": 50.0}]}, east_100km) is False
    assert in_storm({**tc, "storm": None}, east_100km) is False
    assert distance_km({**tc, "center": None}, east_100km) is None


def test_warning_area_eta_band():
    t1 = dt.datetime(2026, 9, 1, 0, 0, tzinfo=JST)
    t2 = t1 + dt.timedelta(hours=24)
    tc = {"forecasts": [
        {"time": t1, "center": (30.0, 130.0), "warning": [{"direction": "全域", "radius_km": 100.0}]},
        {"time": t2, "center": (30.0, 136.0), "warning": [{"direction": "全域", "radius_km": 100.0}]},
    ]}
    # 2 つの円の中間（どちらの円からも約 290 km）、線分から北に約 80 km → 帯の中
    mid = (30.0 + 80 / 111.32, 133.0)
    assert warning_area_eta(tc, mid) == t1
    # 線分から北に約 150 km → 帯の外
    assert warning_area_eta(tc, (30.0 + 150 / 111.32, 133.0)) is None
    # 2 つめの円の中だけ → 帯に入る時刻は最初の側
    assert warning_area_eta(tc, (30.0, 136.5)) == t1
    # 暴風警戒域の無い予報は帯を作らない
    tc2 = {"forecasts": [tc["forecasts"][0], {**tc["forecasts"][1], "warning": None}]}
    assert warning_area_eta(tc2, mid) is None


def test_parse_vpta():
    v = parse_vpta(_read("vpta50_min.xml"))
    assert v["event_id"] == "TC2001"
    assert v["report_datetime"] == "2021-03-19T16:55:00+09:00"
    assert v["probs"]["440010"] == {"24h": 0, "5d": 94}
    assert v["probs"]["400041"] == {"24h": 0, "5d": 97}
    assert "400040" not in v["probs"]


def test_vpta_class15_fallback():
    v = parse_vpta(_read("vpta50_min.xml"))
    assert prob_for(v, ["400041", "400040"]) == {"24h": 0, "5d": 97}
    assert prob_for(v, ["999999", "440010"]) == {"24h": 0, "5d": 94}
    assert prob_for(v, ["999999"]) is None


def test_warning_area_eta_band_from_analysis():
    t0 = dt.datetime(2026, 9, 1, 9, 0, tzinfo=JST)  # synthetic
    t1 = t0 + dt.timedelta(hours=24)
    tc = {
        "center": (30.0, 130.0),
        "storm": [{"direction": "全域", "radius_km": 100.0}],
        "analysis_time": t0,
        "forecasts": [{"time": t1, "center": (30.0, 136.0), "warning": [{"direction": "全域", "radius_km": 100.0}]}],
    }
    # 80 km north of the midpoint: inside neither circle, inside the band
    assert warning_area_eta(tc, (30.0 + 80 / 111.32, 133.0)) == t0
    assert warning_area_eta(tc, (30.0 + 150 / 111.32, 133.0)) is None
    assert warning_area_eta({**tc, "storm": None}, (30.0 + 80 / 111.32, 133.0)) is None
