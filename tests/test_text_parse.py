"""文章の気象情報の解析（HA 非依存）。固定データは気象庁の実物を縮めたもの。"""
import datetime as dt
import json
import pathlib

from custom_components.jma_weather.text_parse import (
    center_of,
    latest_report,
    parse_text_xml,
    row_tags,
    select_rows,
    senjo_active,
)

FX = pathlib.Path(__file__).parent / "fixtures"
ROWS = json.loads((FX / "information_min.json").read_text())
AREA = {"centers": {"010900": {"name": "九州北部地方（山口県を含む）",
                               "children": ["350000", "400000", "410000", "420000", "430000", "440000"]},
                    "010100": {"name": "北海道地方", "children": ["011000"]}}}
UTC = dt.UTC


def test_center_of():
    assert center_of(AREA, "440000") == "010900"
    assert center_of(AREA, "999999") is None
    assert center_of({}, "440000") is None


def test_select_rows():
    rows = select_rows(ROWS, "440000", "010900")
    kinds = [(r["kind"], r["areaCodes"][0]) for r in rows]
    assert ("pref", "440000") in kinds and ("sokuho", "440000") in kinds and ("region", "010900") in kinds
    assert all(r["areaCodes"][0] in ("440000", "010900") for r in rows)
    assert not any(r.get("dataType") == "pdf" for r in rows)
    assert len([r for r in rows if r["kind"] == "pref"]) == 3
    assert len([r for r in rows if r["kind"] == "region"]) == 3
    assert "kind" not in ROWS[0]  # input unchanged
    tide = select_rows(ROWS, "370000", None)
    assert [r["kind"] for r in tide] == ["tide"]
    assert select_rows(ROWS, "440000", None) == [r for r in rows if r["kind"] != "region"]


def test_row_tags():
    row = {"infoTag": [{"condition": "大雨 落雷 突風"}, {"condition": "落雷 竜巻"}]}
    assert row_tags(row) == ["大雨", "落雷", "突風", "竜巻"]
    assert row_tags({}) == []


def test_parse_text_xml():
    p = parse_text_xml((FX / "vpfj51_440000.xml").read_text())
    assert p["title"] == "大分県気象解説情報（大雨・落雷・突風）"
    assert p["headline"]
    assert p["tags"] == ["大雨", "落雷", "突風"]
    assert p["areas"]
    assert p["report_datetime"] == "2026-12-05T16:24:00+09:00"
    assert p["info_type"] == "発表" and p["serial"] and p["event_id"]
    assert p["summary"] and p["advice"]
    assert p["last_issue"] is False
    last = parse_text_xml((FX / "vpfj51_130000_last.xml").read_text())
    assert last["last_issue"] is True
    assert last["notes"].startswith("今後発表する防災気象情報に留意してください。")
    assert last["areas"] == ["東京地方", "伊豆諸島北部", "伊豆諸島南部", "小笠原諸島"]


def test_parse_sokuho_xml():
    p = parse_text_xml((FX / "vpbs50_440000.xml").read_text())
    assert p["title"] == "大分県気象防災速報（線状降水帯直前予測）"
    assert p["tags"] == ["線状降水帯直前"]
    assert p["areas"] == ["北部"]
    assert p["summary"] == "" and p["advice"] == ""


def test_latest_report_24h():
    rows = select_rows(ROWS, "440000", "010900")
    t = dt.datetime(2026, 12, 6, 5, 33, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    r = latest_report(rows, "pref", t + dt.timedelta(hours=23))
    assert r is not None and r["jsonName"] == "20261205203725_0_VPFJ51_440000"
    assert latest_report(rows, "pref", t + dt.timedelta(hours=25)) is None
    reg = latest_report(rows, "region", t + dt.timedelta(hours=1))
    assert reg["jsonName"] == "20261205203047_0_VPCJ51_010900"
    assert latest_report([], "pref", t) is None


def test_senjo_active_and_area():
    rows = select_rows(ROWS, "440000", "010900")
    now = dt.datetime(2026, 12, 6, 1, 0, tzinfo=UTC)
    s = senjo_active(rows, "440020", now)
    assert s is not None
    assert s["until"] == dt.datetime(2026, 12, 6, 1, 10, tzinfo=UTC)
    assert s["row"]["jsonName"] == "20261205222900_0_VPBS50_440000"  # newest report wins
    assert senjo_active(rows, "440030", now)["until"] == dt.datetime(2026, 12, 6, 1, 20, tzinfo=UTC)
    assert senjo_active(rows, "440010", now) is None


def test_senjo_expired():
    rows = select_rows(ROWS, "440000", "010900")
    late = max(dt.datetime.fromisoformat(c["validTime"].replace("Z", "+00:00"))
               for r in rows if r["kind"] == "sokuho" for c in r.get("senjouChokuzen") or []
               if c["class10Code"] == "440020")
    assert senjo_active(rows, "440020", late + dt.timedelta(minutes=1)) is None
    assert senjo_active(rows, "440020", late - dt.timedelta(minutes=1)) is not None
    # without senjouChokuzen: report + 3 h, areas from areaTag
    row = {"kind": "sokuho", "infoTag": [{"condition": "線状降水帯直前"}],
           "areaTag": [{"code": "440010"}], "reportDatetime": "2026-12-06T07:00:00+09:00"}
    jst = dt.timezone(dt.timedelta(hours=9))
    assert senjo_active([row], "440010", dt.datetime(2026, 12, 6, 9, 59, tzinfo=jst))["until"] == \
        dt.datetime(2026, 12, 6, 10, 0, tzinfo=jst)
    assert senjo_active([row], "440010", dt.datetime(2026, 12, 6, 10, 1, tzinfo=jst)) is None


def test_body_names_region_uses_editorial_office():
    from custom_components.jma_weather.text_parse import body_names
    area = {"offices": {"400000": {"officeName": "福岡管区気象台"},
                        "440000": {"officeName": "大分地方気象台"}}}
    region = {"kind": "region", "jsonName": "20261205203047_0_VPCJ51_010900",
              "editorialOffice": "福岡管区気象台"}
    assert body_names(region, area) == ["20261205203047_0_VPCJ51_400000",
                                        "20261205203047_0_VPCJ51_010900"]
    pref = {"kind": "pref", "jsonName": "20261205072428_0_VPFJ51_440000", "editorialOffice": "大分地方気象台"}
    assert body_names(pref, area) == ["20261205072428_0_VPFJ51_440000"]
    unknown = {**region, "editorialOffice": "どこか"}
    assert body_names(unknown, area) == ["20261205203047_0_VPCJ51_010900"]


def test_body_names_kanto_honcho_alias():
    from custom_components.jma_weather.text_parse import body_names
    area = {"offices": {"130000": {"officeName": "気象庁"}}}
    row = {"kind": "region", "jsonName": "20261205000000_0_VPCJ51_010300", "editorialOffice": "気象庁本庁"}
    assert body_names(row, area)[0] == "20261205000000_0_VPCJ51_130000"


def test_senjo_cancelled_row():
    # synthetic: no cancellation row exists in the real fixture
    rows = select_rows(ROWS, "440000", "010900")
    jst = dt.timezone(dt.timedelta(hours=9))
    now = dt.datetime(2026, 12, 6, 10, 0, tzinfo=jst)
    assert senjo_active(rows, "440030", now) is not None
    src = next(r for r in rows if r["kind"] == "sokuho" and r["eventId"].endswith("_202612060728"))
    cancel = {**src, "infoType": "取消", "jsonName": "cancel_synthetic"}
    assert senjo_active([*rows, cancel], "440030", now) is None
