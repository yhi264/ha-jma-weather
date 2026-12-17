import pathlib

from custom_components.jma_weather.bosai_feed import parse_feed, relevant_entries

FIX = pathlib.Path(__file__).parent / "fixtures"
FEED = (FIX / "extra_min.xml").read_text(encoding="utf-8")


def test_parse_feed_basic():
    entries = parse_feed(FEED)
    assert len(entries) == 4
    e = entries[0]
    assert e["product"] == "VXWW50"
    assert e["office"] == "400000"
    assert e["url"].endswith("_VXWW50_400000.xml")
    assert "久留米市" in e["content"]


def test_relevant_entries_filters_office_and_product():
    entries = parse_feed(FEED)
    rel = relevant_entries(entries, office_code="400000")
    products = {e["product"] for e in rel}
    assert products == {"VPHW50", "VPFJ50"}  # VXWW50 (doshakei) is no longer fetched
    assert all(e["office"] == "400000" for e in rel)


def test_relevant_entries_latest_per_product():
    entries = parse_feed(FEED)
    rel = relevant_entries(entries, office_code="400000")
    assert len(rel) == len({e["product"] for e in rel})


def test_sokuho_prefers_latest_kirokuame_entry():
    from custom_components.jma_weather.bosai_feed import relevant_entries
    e = lambda prod, upd, title, content="": {"product": prod, "office": "440000", "updated": upd,
                                             "title": title, "content": content, "url": f"u_{prod}_{upd}"}
    entries = [
        e("VPBS50", "2026-12-06T00:10:00Z", "府県気象防災速報", "【大分県気象防災速報（記録的短時間大雨）】…"),
        e("VPBS50", "2026-12-06T00:15:00Z", "府県気象防災速報", "【大分県気象防災速報（線状降水帯直前予測）】…"),
    ]
    got = {x["product"]: x for x in relevant_entries(entries, "440000")}
    assert got["VPBS50"]["updated"] == "2026-12-06T00:10:00Z"
    only_senjo = [entries[1]]
    assert relevant_entries(only_senjo, "440000")[0]["updated"] == "2026-12-06T00:15:00Z"


def test_witness_tornado_vphw51_counts_as_tatsumaki():
    """竜巻注意情報（目撃情報付き）VPHW51 も竜巻注意情報として扱い、新しい方を選ぶ。"""
    e = lambda prod, upd: {"product": prod, "office": "110000", "updated": upd,
                           "title": "竜巻注意情報", "content": "", "url": f"u_{prod}_{upd}"}
    rel = relevant_entries([e("VPHW50", "2026-12-06T00:10:00Z"), e("VPHW51", "2026-12-06T00:20:00Z")], "110000")
    assert len(rel) == 1
    assert rel[0]["product"] == "VPHW50"
    assert rel[0]["url"] == "u_VPHW51_2026-12-06T00:20:00Z"
    rel = relevant_entries([e("VPHW51", "2026-12-06T00:20:00Z"), e("VPHW50", "2026-12-06T00:30:00Z")], "110000")
    assert rel[0]["url"] == "u_VPHW50_2026-12-06T00:30:00Z"
