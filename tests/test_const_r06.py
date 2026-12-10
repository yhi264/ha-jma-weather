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
