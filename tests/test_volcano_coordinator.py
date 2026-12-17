"""火山のコーディネーター（JmaVolcanoCoordinator）の試験。一覧は 12/10 の実物、報は気象庁の見本。"""
import datetime as dt
import logging

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import EVENT_VOLCANO
from custom_components.jma_weather.coordinator import JmaVolcanoCoordinator

from test_volcano_parse import _mixed_land_sea_vfvo50
from volcano_fake import JST, NOW, VolcanoFake, read

KAGOSHIMA = (31.560, 130.558)   # 鹿児島市役所（桜島の対象市町村 4620100）
TAKETA = (32.974, 131.398)      # 竹田市役所（阿蘇山から約 30 km、対象ではない）
NEAR_ONTAKE = (35.95, 137.65)   # 御嶽山から約 17 km の点（市町村コードは試験用の 2099999）
OITA = (33.2382, 131.6126)


class _Loc:
    def __init__(self, point):
        self.point = point

    async def async_location(self):
        return self.point, "option"


def _coord(hass, fake, city, point, now=NOW):
    c = JmaVolcanoCoordinator(hass, None, city, "試験市", _Loc(point))
    c._fetch_json = fake.json
    c._fetch_text = fake.text
    c._now = lambda: now
    c._ttl = 0.0
    c._feed_ttl = 0.0
    return c


async def _run(hass, c):
    await c.async_refresh()
    await hass.async_block_till_done()


async def test_level_from_warning_json(hass):
    c = _coord(hass, VolcanoFake(), "4620100", KAGOSHIMA)
    await _run(hass, c)
    assert c.last_update_success
    assert c.data["level"] == 3
    v = [x for x in c.data["volcanoes"] if x["code"] == "506"][0]
    assert v["relation"] == "target"
    c = _coord(hass, VolcanoFake(), "4420800", TAKETA)
    await _run(hass, c)
    assert c.data["level"] == 2  # 阿蘇山（近く）
    assert c.data["ashfall"] is False


async def test_no_events_on_first_fetch(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    fake.add("VFVO50", "vfvo50.xml")
    fake.add("VFVO54", "vfvo54_old.xml")
    c = _coord(hass, fake, "1438200", (35.23, 139.10))
    await _run(hass, c)
    await _run(hass, c)
    assert events == []


async def test_warning_event_for_target_city(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    c = _coord(hass, fake, "1438200", OITA)  # 箱根町（遠い地点でも対象の市町村なら出す）
    await _run(hass, c)
    fake.add("VFVO50", "vfvo50.xml")
    await _run(hass, c)
    await _run(hass, c)
    assert len(events) == 1
    e = events[0].data
    assert e["kind"] == "warning" and e["volcano"] == "箱根山" and e["volcano_code"] == "315"
    assert e["level"] == 5 and e["last_level"] == 1 and e["condition"] == "引上げ"
    assert e["class20_code"] == "1438200" and e["area_name"] == "試験市"


async def test_eruption_event_nearby(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    fake.warn = []
    c = _coord(hass, fake, "2099999", NEAR_ONTAKE)
    await _run(hass, c)
    fake.add("VFVO56", "vfvo56.xml")
    await _run(hass, c)
    fake.add("VFVO56", "vfvo56_cancel.xml")
    await _run(hass, c)
    kinds = [(e.data["kind"], e.data["info_type"]) for e in events]
    assert kinds == [("eruption", "発表"), ("eruption", "取消")]
    assert events[0].data["volcano"] == "御嶽山"


async def test_eruption_not_far(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    c = _coord(hass, fake, "4420100", OITA)
    await _run(hass, c)
    fake.add("VFVO56", "vfvo56.xml")
    fake.add("VFVO56", "vfvo56_cancel.xml")
    await _run(hass, c)
    assert events == []


async def test_ashfall_from_forecast_and_event(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    await _run(hass, c)
    fake.add("VFVO53", "vfvo53_old.xml")  # 定時: イベントなし、量は「降灰」だけで off
    await _run(hass, c)
    assert events == []
    assert c.data["ashfall"] is False
    fake.add("VFVO54", "vfvo54_old.xml")  # 速報: やや多量
    await _run(hass, c)
    assert [e.data["kind"] for e in events] == ["ashfall"]
    assert events[0].data["amount"] == "やや多量の降灰"
    assert c.data["ashfall"] is True
    assert c.data["ash"]["amount"] == "やや多量の降灰"
    assert c.data["ash"]["source"] == "forecast"


async def test_ashfall_ends_after_forecast(hass):
    import datetime as dt
    fake = VolcanoFake()
    fake.add("VFVO54", "vfvo54_old.xml")
    c = _coord(hass, fake, "4620100", KAGOSHIMA, now=NOW + dt.timedelta(hours=2))
    await _run(hass, c)
    assert c.data["ashfall"] is False


async def test_ashfall_warning_release(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    await _run(hass, c)
    fake.add("VFVO70", "vfvo70.xml")
    await _run(hass, c)
    assert c.data["ashfall"] is True
    assert c.data["ash"]["source"] == "warning"
    assert [e.data["kind"] for e in events] == ["ashfall"]
    fake.add("VFVO70", "vfvo70_release.xml")
    await _run(hass, c)
    assert c.data["ashfall"] is False
    assert len(events) == 1


async def test_no_event_after_failure(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    c = _coord(hass, fake, "1438200", OITA)
    await _run(hass, c)
    fake.fail_feed = True
    await _run(hass, c)
    assert not c.last_update_success
    fake.fail_feed = False
    fake.add("VFVO50", "vfvo50.xml")
    await _run(hass, c)
    assert c.last_update_success
    await _run(hass, c)
    assert events == []


async def test_list_failure_continues_without_nearby(hass):
    fake = VolcanoFake()
    fake.fail_list = True
    c = _coord(hass, fake, "4420800", TAKETA)
    await _run(hass, c)
    assert c.last_update_success
    assert c.data["level"] == 0


async def test_volcano_failure_keeps_entry_loaded(hass, setup_volcano_entry):
    entry, vfake, _ = await setup_volcano_entry()
    vfake.fail_warn = True
    await entry.runtime_data.volcano.async_refresh()
    assert entry.state is ConfigEntryState.LOADED
    assert not entry.runtime_data.volcano.last_update_success


async def test_first_body_failure_no_stale_event(hass):
    """起動時に本文が取れなかった報で、あとからイベントを出さない。"""
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    url = fake.add("VFVO54", "vfvo54_old.xml")
    fake.fail_bodies.add(url)
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    await _run(hass, c)
    fake.fail_bodies.clear()
    await _run(hass, c)
    await _run(hass, c)
    assert c.data["ashfall"] is True
    assert events == []


async def test_old_ash_entries_not_fetched(hass):
    """24 時間より前にフィードに載った降灰予報・噴火警報・噴火速報は取らない。"""
    import datetime as dt
    fake = VolcanoFake()
    old = fake.add("VFVO53", "vfvo53_old.xml", when=NOW - dt.timedelta(hours=25))
    new = fake.add("VFVO53", "vfvo53_old.xml", when=NOW - dt.timedelta(hours=1))
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    await _run(hass, c)
    assert new in fake.calls and old not in fake.calls


async def test_newer_flash_supersedes_older(hass):
    """同じ火山の新しい速報・詳細が少量に改めたら、前の速報のやや多量で on にしない。"""
    from volcano_fake import read
    fake = VolcanoFake()
    fake.add("VFVO54", "vfvo54_old.xml")
    light = (read("vfvo54_old.xml")
             .replace("<Name>やや多量の降灰</Name>\n<Code>72</Code>", "<Name>少量の降灰</Name>\n<Code>71</Code>")
             .replace("2021-05-14T12:40:00+09:00</ReportDateTime>", "2021-05-14T12:45:00+09:00</ReportDateTime>"))
    assert light.count("<Code>72</Code>") == 0
    fake.add("VFVO55", "", text=light.replace("<Name>降灰予報（速報）</Name>", "<Name>降灰予報（詳細）</Name>"))
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    await _run(hass, c)
    assert c.data["ashfall"] is False
    assert c.data["ash"]["amount"] == "少量の降灰"


async def test_sea_area_warning_no_event(hass):
    events = async_capture_events(hass, EVENT_VOLCANO)
    fake = VolcanoFake()
    c = _coord(hass, fake, "1438200", OITA)
    await _run(hass, c)
    # synthetic: surrounding-sea warning (Kind 36, city item code 03)
    text = read("vfvo50.xml").replace("<Code>15</Code>", "<Code>36</Code>").replace(
        "<Code>01</Code>", "<Code>03</Code>")
    fake.add("VFVO50", "", text=text)
    await _run(hass, c)
    await _run(hass, c)
    assert events == []


async def test_mixed_land_sea_bulletin(hass):
    """陸の市町村は噴火警報のイベントを受け、同じ報の周辺海域の項の市町村は受けない。"""
    text = _mixed_land_sea_vfvo50()
    for city, expected in (("1438200", 1), ("4621400", 0)):
        events = async_capture_events(hass, EVENT_VOLCANO)
        fake = VolcanoFake()
        c = _coord(hass, fake, city, OITA)
        await _run(hass, c)
        fake.add("VFVO50", "", text=text)
        await _run(hass, c)
        assert len([e for e in events if e.data["kind"] == "warning"]) == expected
        events.clear()
        hass.data.pop("jma_weather", None)  # forget cached bodies between locations


async def test_amount_mixed_formats(hass):
    """旧形式（70〜73）と新形式（30〜37）が同じ市町村に来たら、数字ではなく強さで比べる（K-5）。"""
    # synthetic: the old sample moved to the new sample's hour so both forecasts overlap
    old = read("vfvo54_old.xml").replace("2021-05-14T12:", "2025-08-28T04:").replace(
        "2021-05-14T13:", "2025-08-28T05:")
    # heavy site: old 72 (rank 2) against new 35 (rank 5), both in effect at 05:00
    when = dt.datetime(2025, 8, 28, 5, 0, tzinfo=JST)
    fake = VolcanoFake()
    fake.add("VFVO54", "", when=when, text=old)
    fake.add("VFVO55", "", when=when, text=read("vfvo55_new.xml").replace("<Code>31</Code>", "<Code>35</Code>"))
    c = _coord(hass, fake, "4620100", KAGOSHIMA, now=when)
    await _run(hass, c)
    assert c.data["ashfall"] is True
    assert c.data["ash"]["volcano"].startswith("霧島山")
    # amount site: old 71 (rank 1, not heavy) against new 34 (rank 4, not yet started at 04:40)
    when = dt.datetime(2025, 8, 28, 4, 40, tzinfo=JST)
    fake = VolcanoFake()
    fake.n = 100  # other URLs, the bodies of the first case stay shared in hass
    fake.add("VFVO54", "", when=when, text=old.replace("<Code>72</Code>", "<Code>71</Code>"))
    fake.add("VFVO55", "", when=when, text=read("vfvo55_new.xml").replace("<Code>31</Code>", "<Code>34</Code>"))
    c = _coord(hass, fake, "4620100", KAGOSHIMA, now=when)
    await _run(hass, c)
    assert c.data["ashfall"] is False
    assert c.data["ash"]["volcano"].startswith("霧島山")


async def test_ash_correction_same_time(hass):
    """同じ発表時刻の訂正は、Atom の updated が新しい方が勝つ（並びには依らない）。"""
    fake = VolcanoFake()
    weak = read("vfvo54_old.xml").replace("<Code>72</Code>", "<Code>71</Code>").replace(
        "やや多量の降灰", "少量の降灰")  # synthetic: corrected down to the weaker amount
    fake.add("VFVO54", "vfvo54_old.xml", when=NOW - dt.timedelta(minutes=5))
    fake.add("VFVO54", "", when=NOW, text=weak)
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    await _run(hass, c)
    assert c.data["ash"]["amount"] == "少量の降灰"
    assert c.data["ashfall"] is False
    # reverse add order: the same correction still wins
    fake2 = VolcanoFake()
    fake2.n = 200
    fake2.add("VFVO54", "", when=NOW, text=weak)
    fake2.add("VFVO54", "vfvo54_old.xml", when=NOW - dt.timedelta(minutes=5))
    c2 = _coord(hass, fake2, "4620100", KAGOSHIMA)
    await _run(hass, c2)
    assert c2.data["ash"]["amount"] == "少量の降灰"


async def test_bad_volcano_report_warned_once(hass, caplog):
    fake = VolcanoFake()
    u = fake.add("VFVO54", "", text="<not xml")
    now = {"now": NOW}
    c = _coord(hass, fake, "4620100", KAGOSHIMA)
    c._now = lambda: now["now"]
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            await _run(hass, c)
            now["now"] += dt.timedelta(minutes=10)
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1 and u.rsplit("/", 1)[-1] in warns[0].getMessage()
    assert "4620100" not in warns[0].getMessage()
    assert fake.calls.count(u) <= 2
    assert u in hass.data["jma_weather"]["bad_reports"]
    fake.items.clear()  # leaves the feed -> pruned
    await _run(hass, c)
    assert u not in hass.data["jma_weather"]["bad_reports"]
