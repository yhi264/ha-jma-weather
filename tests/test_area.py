import json
import pathlib

from custom_components.jma_weather.area import (
    list_offices,
    list_municipalities,
    resolve_class10,
)

FIX = pathlib.Path(__file__).parent / "fixtures"
AREA = json.loads((FIX / "area_min.json").read_text(encoding="utf-8"))


def test_list_offices():
    offices = list_offices(AREA)
    assert ("400000", "福岡県") in offices


def test_list_municipalities_under_office():
    munis = dict(list_municipalities(AREA, "400000"))
    assert munis["4020300"] == "久留米市"
    assert munis["4013000"] == "福岡市"


def test_municipalities_sorted_by_code():
    # コード順（行政コード順）であること。名前順だと久留米市が先になるため区別できる。
    codes = [c for c, _ in list_municipalities(AREA, "400000")]
    assert codes == sorted(codes)
    assert codes.index("4013000") < codes.index("4020300")  # 福岡市 が 久留米市 より先


def test_offices_sorted_by_code():
    codes = [c for c, _ in list_offices(AREA)]
    assert codes == sorted(codes)


def test_resolve_class10_from_class20():
    # 久留米市(4020300) → class15(400041) → class10(400040 筑後地方)
    assert resolve_class10(AREA, "4020300") == "400040"
    assert resolve_class10(AREA, "4013000") == "400010"


def test_resolve_class10_unknown():
    assert resolve_class10(AREA, "9999999") is None
