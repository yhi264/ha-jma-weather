import datetime as dt
import pathlib

from custom_components.jma_weather.bosai_parse import (
    parse_tatsumaki,
    parse_kirokuame,
)

FIX = pathlib.Path(__file__).parent / "fixtures"


def _load(name):
    return (FIX / name).read_text(encoding="utf-8")


def test_tatsumaki_active_when_valid_in_future():
    now = dt.datetime(2026, 6, 7, 13, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = parse_tatsumaki(_load("tatsumaki_active.xml"), office_code="400000", now=now)
    assert r["active"] is True
    assert r["valid_until"].startswith("2026-06-07T13:25")


def test_tatsumaki_inactive_when_valid_passed():
    now = dt.datetime(2026, 6, 7, 14, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = parse_tatsumaki(_load("tatsumaki_active.xml"), office_code="400000", now=now)
    assert r["active"] is False


def test_kirokuame_active_within_window():
    now = dt.datetime(2026, 6, 7, 12, 40, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = parse_kirokuame(_load("fuken_kiroku.xml"), now=now)
    assert r["active"] is True
    assert "記録的短時間大雨" in r["headline"]


def test_kirokuame_inactive_for_normal_fuken():
    now = dt.datetime(2026, 6, 7, 12, 5, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = parse_kirokuame(_load("fuken_normal.xml"), now=now)
    assert r["active"] is False


def test_kirokuame_inactive_after_window():
    now = dt.datetime(2026, 6, 7, 14, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = parse_kirokuame(_load("fuken_kiroku.xml"), now=now)
    assert r["active"] is False


def test_kirokuame_detected_by_head_title_only():
    # 見出し本文に語が無くても Head/Title に「記録的短時間大雨」があれば検出
    now = dt.datetime(2026, 6, 7, 12, 40, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = parse_kirokuame(_load("fuken_kiroku_titleonly.xml"), now=now)
    assert r["active"] is True


_JST = dt.timezone(dt.timedelta(hours=9))


def test_tatsumaki_targets_listed_municipality():
    """実物（2026-12-13 21:36 鹿児島）: 大隅地方を含む報で、市町村等に載る垂水市は有効。"""
    now = dt.datetime(2026, 12, 13, 21, 40, tzinfo=_JST)
    r = parse_tatsumaki(_load("tatsumaki_osumi.xml"), office_code="460100", now=now, class20_code="4621400")
    assert r["active"] is True
    assert r["targets_area"] is True
    assert r["target_areas"] == ["大隅地方", "種子島・屋久島地方"]
    assert r["valid_until"].startswith("2026-12-13T22:50")


def test_tatsumaki_other_region_is_inactive():
    """実物（2026-12-13 21:23 鹿児島）: 種子島・屋久島地方だけの報では、大隅地方の垂水市は無効。"""
    now = dt.datetime(2026, 12, 13, 21, 25, tzinfo=_JST)
    r = parse_tatsumaki(_load("tatsumaki_tanegashima.xml"), office_code="460100", now=now, class20_code="4621400")
    assert r["active"] is False
    assert r["targets_area"] is False
    assert r["target_areas"] == ["種子島・屋久島地方"]
    # 同じ報で、載っている屋久島町は有効
    r2 = parse_tatsumaki(_load("tatsumaki_tanegashima.xml"), office_code="460100", now=now, class20_code="4650500")
    assert r2["active"] is True


def test_tatsumaki_without_municipality_list_falls_back_to_prefecture():
    """市町村等の一覧が無い電文は、従来どおり府県単位で有効にする。"""
    now = dt.datetime(2026, 6, 7, 13, 0, tzinfo=_JST)
    r = parse_tatsumaki(_load("tatsumaki_active.xml"), office_code="400000", now=now, class20_code="4012345")
    assert r["active"] is True
    assert r["targets_area"] is None


def _vpbs50():
    import pathlib
    return (pathlib.Path(__file__).parent / "fixtures" / "vpbs50_440000.xml").read_text(encoding="utf-8")


def _now_vpbs():
    import datetime as dt
    return dt.datetime(2026, 12, 6, 7, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))


def test_vpbs50_senjo_not_kirokuame():
    from custom_components.jma_weather.bosai_parse import parse_kirokuame
    assert parse_kirokuame(_vpbs50(), _now_vpbs(), "VPBS50")["report_datetime"] == ""
    # the headline text mentions the phrase but the 情報タグ says otherwise
    xml = _vpbs50().replace("<Text>大分県北部では", "<Text>記録的短時間大雨 大分県北部では", 1)
    assert parse_kirokuame(xml, _now_vpbs(), "VPBS50")["report_datetime"] == ""


def test_vpbs50_kirokuame_by_tag():
    from custom_components.jma_weather.bosai_parse import parse_kirokuame
    # synthetic: assumes the 情報タグ Condition string is "記録的短時間大雨"
    xml = _vpbs50().replace("<Condition>線状降水帯直前</Condition>",
                            "<Condition>記録的短時間大雨</Condition>")
    k = parse_kirokuame(xml, _now_vpbs(), "VPBS50")
    assert k["active"] is True and k["source"] == "VPBS50"
