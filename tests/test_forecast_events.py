"""diff_days の試験。"""
import datetime as dt

from custom_components.jma_weather.forecast_events import diff_days

TODAY = dt.date(2026, 12, 9)


def D(date, source="short", **kw):
    d = {"date": date, "source": source, "weather_code": None, "weather_text": None,
         "condition": None, "pop_max": None, "temp_max": None, "temp_min": None,
         "wind": None, "wave": None, "reliability": None}
    d.update(kw)
    return d


def test_condition_change():
    assert diff_days([D("2026-12-10", condition="cloudy")],
                     [D("2026-12-10", condition="rainy")], TODAY) == [
        {"date": "2026-12-10", "field": "condition", "before": "cloudy", "after": "rainy"}]


def test_no_change_empty():
    a = D("2026-12-10", condition="cloudy", pop_max=30, temp_max=12.0)
    assert diff_days([a], [dict(a)], TODAY) == []


def test_rolled_days_ignored():
    assert diff_days([D("2026-12-08", condition="sunny")],
                     [D("2026-12-16", condition="rainy")], TODAY) == []


def test_today_pop_skipped():
    out = diff_days([D("2026-12-09", pop_max=50, temp_max=10.0)],
                    [D("2026-12-09", pop_max=20, temp_max=12.0)], TODAY)
    assert out == [{"date": "2026-12-09", "field": "temp_max", "before": 10.0, "after": 12.0}]


def test_source_switch_skips_pop():
    out = diff_days([D("2026-12-12", source="week", condition="cloudy", pop_max=30)],
                    [D("2026-12-12", source="short", condition="rainy", pop_max=60)], TODAY)
    assert out == [{"date": "2026-12-12", "field": "condition", "before": "cloudy", "after": "rainy"}]


def test_none_to_value_reported():
    out = diff_days([D("2026-12-10")], [D("2026-12-10", temp_min=5.0)], TODAY)
    assert out == [{"date": "2026-12-10", "field": "temp_min", "before": None, "after": 5.0}]


def test_order_by_date_then_field():
    prev = [D("2026-12-11", condition="sunny", temp_max=1.0), D("2026-12-10", pop_max=10)]
    curr = [D("2026-12-10", pop_max=40), D("2026-12-11", condition="rainy", temp_max=2.0)]
    out = diff_days(prev, curr, TODAY)
    assert [(c["date"], c["field"]) for c in out] == [
        ("2026-12-10", "pop_max"), ("2026-12-11", "condition"), ("2026-12-11", "temp_max")]


def test_pop_source_switch_skips_pop_short_to_short():
    prev = [D("2026-12-11", source="short", pop_max=50, pop_source="week")]
    curr = [D("2026-12-11", source="short", pop_max=70, pop_source="slots")]
    assert diff_days(prev, curr, TODAY) == []


def test_temp_no_longer_forecast_is_not_a_change():
    # 11 時の報は今日の朝の最低を予報しない（値が無くなる）。変化として流さない
    assert diff_days([D("2026-12-09", temp_min=8.0, temp_max=16.0)],
                     [D("2026-12-09", temp_min=None, temp_max=16.0)], TODAY) == []
