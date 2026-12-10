from custom_components.jma_weather.const import WARNING_FEED_URL, PRODUCT_SHUYAKU


def test_warning_feed_and_product():
    assert WARNING_FEED_URL.endswith("/feed/regular.xml")
    assert PRODUCT_SHUYAKU == "VPWS50"


def test_phenomenon_and_kind_of():
    from custom_components.jma_weather.const import (
        LEVEL_ADVISORY, LEVEL_SPECIAL, LEVEL_WARNING, PHENOMENA, kind_of, phenomenon_of)
    assert phenomenon_of("29", "土砂災害注意報") == "dosha"
    assert kind_of("29", "土砂災害注意報") == LEVEL_ADVISORY
    assert phenomenon_of("99", "土砂災害危険警報") == "dosha"
    assert kind_of("99", "土砂災害危険警報") == LEVEL_WARNING
    assert kind_of("98", "土砂災害特別警報") == LEVEL_SPECIAL
    assert phenomenon_of("97", "なにか注意報") == "unknown"
    assert phenomenon_of("03", "大雨警報") == "ooame"
    assert kind_of("33", "") == LEVEL_SPECIAL
    assert any(p["group"] == "dosha" and p["enabled_default"] for p in PHENOMENA)


def test_official_code_table_r06_codes():
    """気象庁の個別コード表（2026-12-10 版）の新しいコードが表にある。"""
    from custom_components.jma_weather.const import (
        LEVEL_SPECIAL, LEVEL_WARNING, PHENOMENA, WARNING_CODES, kind_of, phenomenon_of)
    # 危険警報は名前の補いでは現象が決まらないので、表で引ける必要がある
    assert phenomenon_of("43", "大雨危険警報") == "ooame"
    assert phenomenon_of("48", "高潮危険警報") == "takashio"
    for code in ("09", "39", "49"):
        assert phenomenon_of(code, "") == "dosha"
    assert kind_of("43", "") == LEVEL_WARNING
    assert kind_of("48", "") == LEVEL_WARNING
    assert kind_of("49", "") == LEVEL_WARNING
    assert kind_of("09", "") == LEVEL_WARNING
    assert kind_of("39", "") == LEVEL_SPECIAL
    assert "27" in WARNING_CODES
    groups = {p["group"]: set(p["codes"]) for p in PHENOMENA}
    assert {"43"} <= groups["ooame"]
    assert {"48"} <= groups["takashio"]
    assert {"09", "39", "49"} <= groups["dosha"]
    assert "39" in groups["tokubetsu"]
