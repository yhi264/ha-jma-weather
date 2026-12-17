"""火山の電文と一覧の解析（12/10 の実物の一覧と、気象庁の見本）。"""
import datetime as dt
import json
import pathlib

from custom_components.jma_weather.volcano_parse import (
    ash_heavy,
    ash_rank,
    levels_for,
    parse_ash,
    parse_vfvo50,
    parse_vfvo56,
    parse_vfvo70,
    volcano_points,
)

FIX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
WARN = json.loads((FIX / "volcano_warning.json").read_text(encoding="utf-8"))
POINTS = volcano_points(json.loads((FIX / "volcano_list_min.json").read_text(encoding="utf-8")))
TAKETA = (32.974, 131.398)      # 竹田市役所（阿蘇山から約 30 km、阿蘇山の対象市町村ではない）
FUKUOKA = (33.606, 130.418)     # 福岡県庁（阿蘇山から約 100 km）
MIYAZAKI = (31.911, 131.424)


def _read(name):
    return (FIX / name).read_text(encoding="utf-8")


def test_volcano_points():
    assert POINTS["503"] == ("阿蘇山", (32.884, 131.104))


def test_levels_target_and_nearby():
    r = levels_for(WARN, "4321400", MIYAZAKI, POINTS)  # 阿蘇市（対象）
    assert r["level"] == 2
    aso = [v for v in r["volcanoes"] if v["code"] == "503"][0]
    assert aso["relation"] == "target"
    assert aso["name"] == "阿蘇山"
    r = levels_for(WARN, "4420800", TAKETA, POINTS)  # 竹田市（対象ではないが近い）
    assert r["level"] == 2
    aso = [v for v in r["volcanoes"] if v["code"] == "503"][0]
    assert aso["relation"] == "nearby"
    assert 25 < aso["distance_km"] < 35
    r = levels_for(WARN, "4013000", FUKUOKA, POINTS)
    assert r["level"] == 0
    assert r["volcanoes"] == []


def test_levels_nearby_and_keywords():
    r = levels_for(WARN, "1342100", (27.09, 142.19), POINTS)  # 小笠原村
    assert r["level"] == 0
    codes = {v["code"]: v for v in r["volcanoes"]}
    assert codes["329"]["level"] is None
    assert codes["329"]["keyword"] == "火口周辺危険"
    assert "326" in codes
    assert "331" not in codes  # 周辺海域は入れない


def test_levels_without_location():
    r = levels_for(WARN, "4420800", None, POINTS)
    assert r["level"] == 0
    r = levels_for(WARN, "4620100", None, POINTS)
    assert r["level"] == 3


def test_parse_vfvo50():
    v = parse_vfvo50(_read("vfvo50.xml"))
    assert v["volcano"] == "箱根山"
    assert v["volcano_code"] == "315"
    assert v["level"] == 5
    assert v["last_level"] == 1
    assert v["condition"] == "引上げ"
    assert v["cities"] == {"1438200"}
    assert v["info_type"] == "発表"
    assert v["report_datetime"] == "2020-05-22T13:26:00+09:00"


def test_parse_vfvo56_and_cancel():
    v = parse_vfvo56(_read("vfvo56.xml"))
    assert v["volcano"] == "御嶽山"
    assert v["volcano_code"] == "312"
    assert v["cities"] == {"2042900", "2043200", "2120300", "2122000"}
    assert v["info_type"] == "発表"
    c = parse_vfvo56(_read("vfvo56_cancel.xml"))
    assert c["info_type"] == "取消"
    assert c["cities"] == set()
    assert c["event_id"] == v["event_id"]  # 取消は同じ EventID


def test_ash_threshold_old_and_new():
    assert ash_heavy("71") is False
    assert ash_heavy("72") is True
    assert ash_heavy("73") is True
    assert ash_heavy("75") is False
    assert ash_heavy("70") is False
    assert ash_heavy("31") is False
    assert ash_heavy("32") is True
    assert ash_heavy("37") is True
    assert ash_heavy("40") is False


def test_parse_ash_old():
    a = parse_ash(_read("vfvo54_old.xml"))
    assert a["volcano"] == "桜島"
    assert a["volcano_code"] == "506"
    assert a["kind"] == "速報"
    c = a["by_city"]["4620100"]
    assert c["code"] == "72"  # 噴石の 75 は量に数えない
    assert c["name"] == "やや多量の降灰"
    assert c["until"] == dt.datetime(2021, 5, 14, 13, 31, tzinfo=JST)
    t = parse_ash(_read("vfvo53_old.xml"))
    assert t["kind"] == "定時"
    assert t["by_city"]["4620100"]["code"] == "70"
    assert len(t["by_city"]) == 28


def test_parse_ash_new():
    a = parse_ash(_read("vfvo55_new.xml"))
    assert a["kind"] == "詳細"
    assert len(a["by_city"]) == 18
    assert a["by_city"]["4520500"]["code"] == "37"
    assert a["by_city"]["4520900"]["code"] == "31"
    assert ash_heavy(a["by_city"]["4520900"]["code"]) is False
    s = parse_ash(_read("vfvo54_new.xml"))
    assert s["kind"] == "速報"


def test_parse_vfvo70_and_release():
    v = parse_vfvo70(_read("vfvo70.xml"))
    assert v["by_city"]["4620100"]["active"] is True
    assert v["by_city"]["4620100"]["code"] == "03"
    assert v["by_city"]["4621400"]["active"] is True  # 継続
    assert v["by_city"]["4649200"]["active"] is False  # 00 解除
    r = parse_vfvo70(_read("vfvo70_release.xml"))
    assert r["by_city"]["4620100"]["active"] is False
    assert r["report_datetime"] == "2026-09-18T11:00:00+09:00"


_TWO_PERIODS = """<?xml version="1.0" encoding="UTF-8"?>
<Report xmlns="http://xml.kishou.go.jp/jmaxml1/"><Head xmlns="http://xml.kishou.go.jp/jmaxml1/informationBasis1/">
<Title>t</Title><ReportDateTime>2021-05-14T12:31:00+09:00</ReportDateTime><EventID>506</EventID><InfoType>発表</InfoType></Head>
<Body xmlns="http://xml.kishou.go.jp/jmaxml1/body/volcanology1/">
<VolcanoInfo type="降灰予報（対象火山）"><Item><Kind><Name>降灰予報（詳細）</Name><Code>08</Code></Kind>
<Areas><Area><Name>桜島</Name><Code>506</Code></Area></Areas></Item></VolcanoInfo>
<AshInfos type="降灰予報（詳細）">
<AshInfo type="予報　１時間後"><StartTime>2021-05-14T12:00:00+09:00</StartTime><EndTime>2021-05-14T13:00:00+09:00</EndTime>
<Item><Kind><Name>やや多量の降灰</Name><Code>72</Code></Kind><Areas><Area><Name>鹿児島市</Name><Code>4620100</Code></Area></Areas></Item></AshInfo>
<AshInfo type="予報　２時間後"><StartTime>2021-05-14T13:00:00+09:00</StartTime><EndTime>2021-05-14T18:00:00+09:00</EndTime>
<Item><Kind><Name>少量の降灰</Name><Code>71</Code></Kind><Areas><Area><Name>鹿児島市</Name><Code>4620100</Code></Area></Areas></Item></AshInfo>
</AshInfos></Body></Report>"""


def test_ash_heavy_window_is_its_own():
    """やや多量の時間帯は、その時間帯だけ（あとの少量の時間帯まで伸ばさない）。"""
    c = parse_ash(_TWO_PERIODS)["by_city"]["4620100"]
    assert c["code"] == "72"
    assert c["until"] == dt.datetime(2021, 5, 14, 18, 0, tzinfo=JST)
    assert c["heavy_from"] == dt.datetime(2021, 5, 14, 12, 0, tzinfo=JST)
    assert c["heavy_until"] == dt.datetime(2021, 5, 14, 13, 0, tzinfo=JST)


def test_levels_selected_volcanoes():
    """Selected volcanoes are watched whatever the distance; unselected nearby ones are not."""
    r = levels_for(WARN, "4420800", FUKUOKA, POINTS, selected={"503"})  # 阿蘇山 is ~100 km away
    assert [v["code"] for v in r["volcanoes"]] == ["503"]
    assert r["volcanoes"][0]["relation"] == "selected"
    assert r["level"] == 2
    r = levels_for(WARN, "4420800", TAKETA, POINTS, selected={"329"})  # 阿蘇山 is near but not chosen
    assert [v["code"] for v in r["volcanoes"]] == ["329"]
    r = levels_for(WARN, "4321400", MIYAZAKI, POINTS, selected={"329"})  # 阿蘇市: its target is always kept
    assert {v["code"]: v["relation"] for v in r["volcanoes"]} == {"503": "target", "329": "selected"}


def test_watched_volcanoes():
    from custom_components.jma_weather.volcano_parse import watched_volcanoes
    warned = levels_for(WARN, "4321400", MIYAZAKI, POINTS)["volcanoes"]  # 阿蘇市: 阿蘇山 is a target
    w = watched_volcanoes(warned, POINTS, TAKETA, 60)
    assert w[0]["code"] == "503" and w[0]["relation"] == "target" and w[0]["level"] == 2
    assert [v["code"] for v in w[1:]] == ["502", "514", "513"]  # by distance from 竹田市
    w = watched_volcanoes(warned, POINTS, TAKETA, 60, selected={"312"})
    assert [(v["code"], v["relation"]) for v in w] == [("503", "target"), ("312", "selected")]
    assert w[1]["level"] is None
    assert watched_volcanoes([], {}, TAKETA, 60) == []


def test_ash_rank_cross_table():
    """旧（70〜73）と新（30〜37）の降灰の量の表を一つの順位で比べる（K-5）。"""
    assert ash_rank("71") < ash_rank("35")
    assert ash_rank("72") == ash_rank("32")
    assert ash_rank("70") == ash_rank("30") == 0
    assert ash_rank("73") == ash_rank("33")
    assert ash_rank("37") > ash_rank("36") > ash_rank("35") > ash_rank("34") > ash_rank("33")
    assert ash_rank("75") == -1 and ash_rank("") == -1


def test_vfvo50_sea_flag():
    assert parse_vfvo50(_read("vfvo50.xml"))["sea"] is False
    # synthetic: surrounding-sea warning (Kind 36, city item code 03)
    text = _read("vfvo50.xml").replace("<Code>15</Code>", "<Code>36</Code>").replace(
        "<Code>01</Code>", "<Code>03</Code>")
    assert parse_vfvo50(text)["sea"] is True


def test_vfvo70_duplicate_city_keeps_strongest():
    base = parse_vfvo70(_read("vfvo70.xml"))
    assert base["by_city"]["4621400"]["code"] == "02"
    assert base["by_city"]["4621400"]["last_code"] == "02"  # from LastKind
    # synthetic: the city 4621400 appears again, later, with the weaker code 01
    text = _read("vfvo70.xml").replace("<Code>4646800</Code>", "<Code>4621400</Code>")
    assert parse_vfvo70(text)["by_city"]["4621400"]["code"] == "02"


def _mixed_land_sea_vfvo50() -> str:
    """synthetic: the land city 1438200 keeps item 01, and a second city 4621400 gets a surrounding-sea item 03."""
    text = _read("vfvo50.xml")
    body = text.index("<Body")
    i = text.index('<VolcanoInfo type="噴火警報・予報（対象市町村等）">', body)
    j = text.index("<Item>", i)
    sea_item = ("<Item><Kind><Name>噴火警報（周辺海域）</Name><Code>03</Code><Condition>発表</Condition></Kind>"
                '<Areas codeType="気象・地震・火山情報／市町村等"><Area><Name>試験町</Name>'
                "<Code>4621400</Code></Area></Areas></Item>")
    return text[:j] + sea_item + text[j:]


def test_vfvo50_mixed_land_sea_bulletin():
    r = parse_vfvo50(_mixed_land_sea_vfvo50())
    assert r["sea"] is False
    assert r["sea_cities"] == {"4621400"}
    assert "1438200" in r["cities"] and "4621400" in r["cities"]
