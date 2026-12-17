"""指定河川洪水予報（VXKO）の解析と川の一覧。"""
import datetime as dt
import pathlib

from custom_components.jma_weather.kozui_parse import (
    level_of,
    load_rivers,
    newer,
    parse_vxko,
    river_label,
)

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))


def read(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


def test_parse_real_lv3():
    r = parse_vxko(read("vxko_lv3_rokkaku.xml"))
    assert r["river_code"] == "890904000100"
    assert r["river_name"] == "六角川"
    assert r["level"] == 3
    assert r["kind_code"] == "30"
    assert r["kind"] == "レベル３氾濫警報"
    assert r["condition"] == "レベル３氾濫警報（発表）"
    assert r["offices"] == ["410000"]
    assert r["info_type"] == "発表"
    assert r["serial"] == 1
    assert r["headline"].startswith("【警戒レベル３相当情報［洪水］】")
    assert r["report_datetime"] == dt.datetime(2026, 12, 6, 19, 40, 40, tzinfo=JST)
    assert r["report_datetime"].tzinfo is not None
    assert r["title"] == "六角川レベル３氾濫警報"


def test_parse_real_release():
    r = parse_vxko(read("vxko_release_chikugo.xml"))
    assert r["level"] == 0
    assert r["kind_code"] == "10"
    assert r["river_name"] == "筑後川上中流部"
    assert r["offices"] == ["400000", "440000", "410000"]


def test_parse_sample_lv5():
    r = parse_vxko(read("vxko_sample_lv5.xml"))
    assert r["kind_code"] == "53"
    assert r["level"] == 5


def test_level_of():
    assert level_of("21", "") == 2
    assert level_of("41", "") == 4
    assert level_of("10", "") == 0
    assert level_of("99", "レベル３氾濫警報") == 3
    assert level_of("99", "なにか") is None


def _rewrite_kind(text: str, code: str, name: str) -> str:
    return text.replace("<Code>30</Code>", f"<Code>{code}</Code>").replace(
        "<Name>レベル３氾濫警報</Name>", f"<Name>{name}</Name>"
    )


def test_cancel_keeps_report():
    text = _rewrite_kind(read("vxko_lv3_rokkaku.xml"), "99", "").replace(
        "<InfoType>発表</InfoType>", "<InfoType>取消</InfoType>"
    )
    r = parse_vxko(text)
    assert r is not None
    assert r["info_type"] == "取消"
    assert r["river_code"] == "890904000100"


def test_unknown_kind_dropped():
    text = _rewrite_kind(read("vxko_lv3_rokkaku.xml"), "99", "なにか")
    assert parse_vxko(text) is None


def test_rivers_table():
    rivers = load_rivers()
    assert len(rivers) == 338
    assert rivers["890904000300"] == "牛津川"
    assert rivers["840403000102"] == "信濃川下流・中ノ口川"
    assert river_label("890904000300", "牛津川") == "牛津川（九州）"
    assert river_label("020036000100", "堤川") == "堤川（青森県）"
    assert river_label("990000000000", "どこか") == "どこか"


def test_newer():
    t = dt.datetime(2026, 12, 6, 10, 0, tzinfo=JST)
    a = {"report_datetime": t + dt.timedelta(minutes=1), "serial": 1}
    b = {"report_datetime": t, "serial": 5}
    assert newer(a, b)
    assert not newer(b, a)
    c = {"report_datetime": t, "serial": 6}
    assert newer(c, b)
    assert not newer(b, dict(b))
    assert not newer(dict(b), b)
