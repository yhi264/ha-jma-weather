"""forecast_parse の試験（材料は 2026-12-09 17 時の実物）。"""
import copy
import datetime as dt
import json
import pathlib

import pytest

from custom_components.jma_weather.forecast_parse import (
    carry_over,
    day_for,
    parse_forecast,
    parse_overview,
    pop_now,
    resolve_areas,
    weather_condition,
)

FX = pathlib.Path(__file__).parent / "fixtures"
FA = json.loads((FX / "forecast_area_min.json").read_text())
WA = json.loads((FX / "week_area_min.json").read_text())
F130 = json.loads((FX / "forecast_130000.json").read_text())
F440 = json.loads((FX / "forecast_440000.json").read_text())
OV = json.loads((FX / "overview_130000.json").read_text())
JST = dt.timezone(dt.timedelta(hours=9))


def _tokyo():
    return parse_forecast(F130, resolve_areas(FA, WA, "130000", "130010"))


def _day(d, date):
    return next(x for x in d["days"] if x["date"] == date)


def test_resolve_tokyo():
    r = resolve_areas(FA, WA, "130000", "130010")
    assert {k: r[k] for k in ("class10", "amedas", "week_code", "week_amedas")} == {
        "class10": "130010", "amedas": "44132", "week_code": "130010", "week_amedas": "44132"}
    assert r["week_candidates"][0] == {"week": "130010", "amedas": "44132"}


def test_resolve_week_fallback_first_entry():
    r = resolve_areas(FA, WA, "440000", "440020")
    assert r["amedas"] == "83051"
    assert r["week_code"] == "440000"
    assert r["week_amedas"] == "83216"


def test_resolve_unknown_raises():
    with pytest.raises(ValueError):
        resolve_areas(FA, WA, "130000", "999999")
    with pytest.raises(ValueError):
        resolve_areas(FA, WA, "999999", "130010")


def test_parse_tokyo_short_days():
    d = _tokyo()
    assert d["report_datetime"] == "2026-12-09T17:00:00+09:00"
    day10 = _day(d, "2026-12-10")
    assert day10["source"] == "short"
    assert day10["weather_code"] == "302"
    assert day10["weather_text"] == "雨　時々　くもり"
    assert day10["pop_max"] == 60
    assert day10["temp_min"] == 8.0
    assert day10["temp_max"] == 10.0
    assert day10["wave"] == "０．５メートル"
    assert day10["wind"] == "北の風"
    day09 = _day(d, "2026-12-09")
    assert day09["source"] == "short"
    assert day09["pop_max"] == 50


def test_parse_tokyo_week_days():
    d = _tokyo()
    dates = [x["date"] for x in d["days"]]
    assert dates == sorted(dates)
    assert dates[0] == "2026-12-09"
    assert dates[-1] == "2026-12-16"
    day13 = _day(d, "2026-12-13")
    assert day13["source"] == "week"
    assert day13["reliability"] == "C"
    assert day13["pop_max"] == 30
    assert day13["temp_max"] == 13.0
    assert day13["temp_min"] == 7.0
    assert day13["wind"] is None
    # 短期の日は週間の値で欠けを補う（11 日は短期に気温が無い）
    day11 = _day(d, "2026-12-11")
    assert day11["source"] == "short"
    assert day11["temp_max"] == 14.0
    assert day11["reliability"] is None  # 週間の 2 日目は信頼度が空
    assert day11["pop_max"] == 50  # 短期の枠が無いので週間で補う


def test_parse_usuki_week_from_office_area():
    d = parse_forecast(F440, resolve_areas(FA, WA, "440000", "440020"))
    assert any(x["source"] == "week" for x in d["days"])
    assert all(x["date"] for x in d["days"])


def test_parse_missing_week_area_no_week_days():
    areas = {**resolve_areas(FA, WA, "130000", "130010"),
             "week_candidates": [{"week": "000000", "amedas": "00000"}]}
    d = parse_forecast(F130, areas)
    assert all(x["source"] == "short" for x in d["days"])


def test_condition_rules():
    assert weather_condition("100", "晴れ") == "sunny"
    assert weather_condition("200", "くもり") == "cloudy"
    assert weather_condition("302", "雨　時々　くもり") == "rainy"
    assert weather_condition("400", "雪") == "snowy"
    assert weather_condition("303", "雨　時々　雪") == "snowy-rainy"
    assert weather_condition("300", "雨　所により　雷を伴う") == "lightning-rainy"
    # snow with thunder is snow, not a thunderstorm with rain (real texts of 2026-12-26)
    assert weather_condition("200", "くもり　所により　雪　で　雷を伴う") == "snowy"
    assert weather_condition("205", "くもり　時々　雪　所により　夜　雷　を伴う") == "snowy"
    assert weather_condition("250", "") == "snowy"
    assert weather_condition("450", "") == "snowy"
    # rain or sleet mixed in: still the thunderstorm
    assert weather_condition("207", "くもり　時々　雨か雪　所により　雷を伴う") == "lightning-rainy"
    assert weather_condition("427", "雪　一時　みぞれ　所により　雷を伴う") == "lightning-rainy"
    assert weather_condition("101", "晴れ　時々　くもり") == "partlycloudy"
    assert weather_condition("201", "くもり　時々　晴れ") == "partlycloudy"
    assert weather_condition("308", "大雨") == "pouring"
    assert weather_condition("200", "くもり　所により　霧") == "fog"


def test_day_for_and_pop_now():
    d = _tokyo()
    assert day_for(d["days"], dt.date(2026, 12, 10), 1)["date"] == "2026-12-11"
    assert day_for(d["days"], dt.date(2026, 12, 10), 0)["date"] == "2026-12-10"
    assert day_for(d["days"], dt.date(2026, 12, 20), 0) is None
    assert pop_now(d["pop_slots"], dt.datetime(2026, 12, 10, 7, 0, tzinfo=JST)) == 50
    assert pop_now(d["pop_slots"], dt.datetime(2026, 12, 12, 7, 0, tzinfo=JST)) is None


def test_parse_overview():
    o = parse_overview(OV)
    assert o["report_datetime"] == "2026-12-09T16:39:00+09:00"
    assert o["headline"] == ""
    assert o["text"].startswith("　前線が")


def test_condition_without_text_uses_code_table():
    assert weather_condition("101", "") == "partlycloudy"
    assert weather_condition("201", "") == "partlycloudy"
    assert weather_condition("203", "") == "rainy"
    assert weather_condition("999", "") == "cloudy"


def test_week_area_duplicate_srf_picks_present_area():
    # 130030 は week_area に 2 回（130100 → 130030）。報にあるのは 130030
    d = parse_forecast(F130, resolve_areas(FA, WA, "130000", "130030"))
    week = [x for x in d["days"] if x["source"] == "week"]
    assert week and week[0]["temp_max"] is not None


def test_pop_source_tracked():
    d = _tokyo()
    assert _day(d, "2026-12-10")["pop_source"] == "slots"
    assert _day(d, "2026-12-11")["pop_source"] == "week"  # 短期の日だが枠が無い
    assert _day(d, "2026-12-13")["pop_source"] == "week"


def test_week_days_have_approx_text():
    d = _tokyo()
    assert _day(d, "2026-12-13")["weather_text"] == "曇時々晴"  # 201


def _report_11():
    """F130 から、11 時の報（今の枠 12:00 と、今日の最高気温 09:00 = 12.0 がある）を手で作る。"""
    f = copy.deepcopy(F130)
    f[0]["reportDatetime"] = "2026-12-09T11:00:00+09:00"
    ts1 = f[0]["timeSeries"][1]
    ts1["timeDefines"] = ["2026-12-09T12:00:00+09:00", "2026-12-09T18:00:00+09:00"] + ts1["timeDefines"][1:]
    a1 = ts1["areas"][0]
    a1["pops"] = ["30", "40"] + a1["pops"][1:]
    ts2 = f[0]["timeSeries"][2]
    ts2["timeDefines"] = ["2026-12-09T09:00:00+09:00"] + ts2["timeDefines"]
    for a in ts2["areas"]:
        a["temps"] = ["12.0"] + a["temps"]
    return parse_forecast(f, resolve_areas(FA, WA, "130000", "130010"))


def test_carry_over_prev_slot():
    prev, cur = _report_11(), _tokyo()
    assert prev["pop_slots"][0]["start"] == "2026-12-09T12:00:00+09:00"
    out = carry_over(prev, cur, dt.date(2026, 12, 9))
    assert out["pop_slots"][0] == {"start": "2026-12-09T12:00:00+09:00", "pop": 30}
    assert out["pop_slots"][1:] == cur["pop_slots"]
    assert pop_now(out["pop_slots"], dt.datetime(2026, 12, 9, 17, 30, tzinfo=JST)) == 30
    assert pop_now(cur["pop_slots"], dt.datetime(2026, 12, 9, 17, 30, tzinfo=JST)) is None
    assert _day(out, "2026-12-09")["pop_max"] == _day(cur, "2026-12-09")["pop_max"]
    assert carry_over(None, cur, dt.date(2026, 12, 9)) == cur


def test_carry_over_temp_max_today():
    prev, cur = _report_11(), _tokyo()
    assert _day(prev, "2026-12-09")["temp_max"] == 12.0
    assert _day(cur, "2026-12-09")["temp_max"] is None
    out = carry_over(prev, cur, dt.date(2026, 12, 9))
    assert _day(out, "2026-12-09")["temp_max"] == 12.0
    assert _day(out, "2026-12-10") == _day(cur, "2026-12-10")
    assert _day(cur, "2026-12-09")["temp_max"] is None  # cur は変えない
    # 今日でない日の最高は引き継がない
    out2 = carry_over(prev, cur, dt.date(2026, 12, 10))
    assert _day(out2, "2026-12-09")["temp_max"] is None


def _report_11_dup_min():
    """11 時の報の形: 今日の 00:00 に日中の最高と同じ値が入る（朝の最低はもう予報しない）。"""
    f = copy.deepcopy(F130)
    f[0]["reportDatetime"] = "2026-12-09T11:00:00+09:00"
    ts2 = f[0]["timeSeries"][2]
    ts2["timeDefines"] = ["2026-12-09T00:00:00+09:00", "2026-12-09T09:00:00+09:00"] + ts2["timeDefines"]
    for a in ts2["areas"]:
        a["temps"] = ["16", "16"] + a["temps"]
    if len(f) > 1:
        # the week part may list today too; its minimum must not fill today's either
        for ts in f[1]["timeSeries"][1:2]:
            ts["timeDefines"] = ["2026-12-09T00:00:00+09:00"] + ts["timeDefines"]
            for a in ts["areas"]:
                a["tempsMin"] = ["5"] + a.get("tempsMin", [])
                a["tempsMax"] = ["16"] + a.get("tempsMax", [])
        ts0 = f[1]["timeSeries"][0]
        ts0["timeDefines"] = ["2026-12-09T00:00:00+09:00"] + ts0["timeDefines"]
        for a in ts0["areas"]:
            for k in ("weatherCodes", "pops", "reliabilities"):
                if k in a:
                    a[k] = [a[k][0]] + a[k]
    return parse_forecast(f, resolve_areas(FA, WA, "130000", "130010"))


def test_today_min_equal_to_max_is_dropped():
    d = _report_11_dup_min()
    today = _day(d, "2026-12-09")
    assert today["temp_max"] == 16.0
    assert today["temp_min"] is None
    # tomorrow keeps its morning minimum
    assert _day(d, "2026-12-10")["temp_min"] is not None


@pytest.mark.parametrize("lo,hi", [("7", "6"), ("6", "4"), ("4", "16")])
def test_today_min_is_dropped_whatever_its_value(lo, hi):
    # 2026-12-26: on a day that cools down, today's 00:00 value came above the daytime maximum
    f = copy.deepcopy(F130)
    f[0]["reportDatetime"] = "2026-12-09T05:00:00+09:00"
    ts2 = f[0]["timeSeries"][2]
    ts2["timeDefines"] = ["2026-12-09T00:00:00+09:00", "2026-12-09T09:00:00+09:00"] + ts2["timeDefines"]
    for a in ts2["areas"]:
        a["temps"] = [lo, hi] + a["temps"]
    d = parse_forecast(f, resolve_areas(FA, WA, "130000", "130010"))
    assert _day(d, "2026-12-09")["temp_max"] == float(hi)
    assert _day(d, "2026-12-09")["temp_min"] is None
    assert _day(d, "2026-12-10")["temp_min"] is not None


def test_blend_today_min_switches_to_observed_at_9():
    from custom_components.jma_weather.forecast_parse import blend_today
    at = lambda h: dt.datetime(2026, 12, 9, h, 30, tzinfo=JST)  # noqa: E731
    # before 9: the lower of forecast and observed
    assert blend_today(16.0, 5.0, 12.0, 6.0, at(7))["temp_min"] == (5.0, "forecast")
    assert blend_today(16.0, 5.0, 12.0, 4.0, at(7))["temp_min"] == (4.0, "observed")
    # from 9: observed even when it stayed above the forecast
    assert blend_today(16.0, 5.0, 12.0, 6.0, at(9))["temp_min"] == (6.0, "observed")
    # no forecast minimum (5:00/11:00 reports): observed
    assert blend_today(16.0, None, 12.0, 6.0, at(7))["temp_min"] == (6.0, "observed")
    # no observation: forecast
    assert blend_today(16.0, 5.0, None, None, at(20))["temp_min"] == (5.0, "forecast")
    assert blend_today(None, None, None, None, at(20))["temp_min"] == (None, None)


def test_blend_today_max_switches_to_observed_at_15():
    from custom_components.jma_weather.forecast_parse import blend_today
    at = lambda h: dt.datetime(2026, 12, 9, h, 30, tzinfo=JST)  # noqa: E731
    # before 15: the higher of forecast and observed
    assert blend_today(16.0, 5.0, 12.0, 6.0, at(11))["temp_max"] == (16.0, "forecast")
    assert blend_today(16.0, 5.0, 17.0, 6.0, at(11))["temp_max"] == (17.0, "observed")
    # from 15: observed even when the forecast was not reached
    assert blend_today(16.0, 5.0, 14.0, 6.0, at(15))["temp_max"] == (14.0, "observed")
    assert blend_today(None, 5.0, 14.0, 6.0, at(11))["temp_max"] == (14.0, "observed")
    assert blend_today(16.0, 5.0, None, None, at(20))["temp_max"] == (16.0, "forecast")
