"""台風のコーディネーター（JmaTyphoonCoordinator）の試験。報は気象庁の見本を、中心と時刻を書き換えて使う。"""
import datetime as dt

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.jma_weather.const import EVENT_TYPHOON
from custom_components.jma_weather.coordinator import JmaTyphoonCoordinator

from typhoon_fake import ENDED, NOW, OITA, OTHER, STORM, TD, TS, VPTA, TyphoonFake, body

H = dt.timedelta(hours=1)
NEAR = (33.3, 131.7)       # 大分市役所から約 10 km（暴風域 150 km の中）
FAR = (25.5, 125.5)        # 見本のままの位置（宮古島の北）
SAPPORO = (43.06, 141.35)  # 見本の予報の暴風警戒域（最大 650 km）から外れる地点


class _Loc:
    def __init__(self, point=OITA, fail=False):
        self.point, self.fail = point, fail

    async def async_location(self):
        if self.fail:
            raise OSError("no location")
        return self.point, "option"


def _coord(hass, fake, now, loc=None):
    c = JmaTyphoonCoordinator(hass, None, "440010", "4420100", "大分市", loc or _Loc())
    c._fetch_json = fake.json
    c._fetch_text = fake.text
    c._now = lambda: now["now"]
    c._feed_ttl = 0.0
    return c


async def _run(hass, c):
    await c.async_refresh()
    await hass.async_block_till_done()


async def test_no_typhoon_is_quiet(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    now = {"now": NOW}
    c = _coord(hass, TyphoonFake(), now)
    await _run(hass, c)
    await _run(hass, c)
    assert c.last_update_success
    assert c.data["typhoons"] == []
    assert c.data["nearest"] is None
    assert c.data["prob_24h"] == 0 and c.data["prob_5d"] == 0
    assert c.data["in_storm"] is False
    assert events == []


async def test_no_events_on_first_fetch(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - H, center=NEAR, fc0=NEAR))
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert c.data["in_storm"] is True
    assert c.data["nearest"]["number"] == "1718"
    assert c.data["nearest"]["distance_km"] < 20
    assert events == []
    await _run(hass, c)
    assert events == []


async def test_formed_once_on_upgrade(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    fake.add("VPTW60", body(TD, NOW - H))
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    fake.add("VPTW60", body(TS, NOW), feed=OTHER)  # 同じ TC1725 が台風に
    await _run(hass, c)
    await _run(hass, c)
    formed = [e.data for e in events if e.data["kind"] == "formed"]
    assert len(formed) == 1
    assert formed[0]["class20_code"] == "4420100" and formed[0]["area_name"] == "大分市"
    assert formed[0]["event_id"] == "TC1725"
    assert formed[0]["report_datetime"] == NOW.isoformat()


async def test_two_typhoons_one_ended(hass):
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - H, event_id="TC2610", center=NEAR))
    fake.add("VPTW61", body(STORM, NOW - H, event_id="TC2611", center=FAR))
    fake.add("VPTA50", VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC2610</EventID>"))
    fake.add("VPTA50", VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC2611</EventID>"))
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert {t["event_id"] for t in c.data["typhoons"]} == {"TC2610", "TC2611"}
    assert c.data["prob_5d"] == 96  # class15 440020（試験用の area）の値
    assert set(c.data["prob_by_typhoon"]) == {"TC2610", "TC2611"}
    fake.add("VPTW60", body(ENDED, NOW, event_id="TC2610"))  # 近い方が温帯低気圧に
    await _run(hass, c)
    assert [t["event_id"] for t in c.data["typhoons"]] == ["TC2611"]
    assert c.data["nearest"]["event_id"] == "TC2611"
    assert set(c.data["prob_by_typhoon"]) == {"TC2611"}
    assert c.data["in_storm"] is False


async def test_old_report_is_ended(hass):
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - 13 * H, center=NEAR))
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert c.data["typhoons"] == []
    assert c.data["in_storm"] is False


async def test_storm_enter_leave(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - 2 * H, center=FAR))
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    fake.add("VPTW60", body(STORM, NOW - H, center=NEAR))
    await _run(hass, c)
    fake.add("VPTW60", body(STORM, NOW, center=(36.0, 136.0)))
    await _run(hass, c)
    kinds = [e.data["kind"] for e in events if e.data["kind"].startswith("storm")]
    assert kinds == ["storm_entered", "storm_left"]
    entered = next(e.data for e in events if e.data["kind"] == "storm_entered")
    assert entered["number"] == "1718" and entered["distance_km"] < 20


async def test_warning_area_event_once(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - 2 * H))
    now = {"now": NOW}
    c = _coord(hass, fake, now, loc=_Loc(SAPPORO))
    await _run(hass, c)
    assert c.data["typhoons"][0]["eta"] is None
    fake.add("VPTW60", body(STORM, NOW - H, fc0=(43.0, 141.3)))  # 3 時間後の予報円が地点の近く
    await _run(hass, c)
    await _run(hass, c)
    wa = [e.data for e in events if e.data["kind"] == "warning_area"]
    assert len(wa) == 1
    assert wa[0]["eta"] == "2017-09-14T00:00:00+09:00"


async def test_no_event_after_failure(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    fake.fail_feeds.add(OTHER)  # 片方のフィードの失敗でも失敗にする
    await _run(hass, c)
    assert not c.last_update_success
    fake.fail_feeds.clear()
    fake.add("VPTW60", body(TS, NOW))
    fake.add("VPTW60", body(STORM, NOW, event_id="TC2612", center=NEAR))
    await _run(hass, c)
    assert c.last_update_success
    assert events == []
    await _run(hass, c)
    assert events == []


async def test_body_failure_retried(hass):
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    url = fake.add("VPTW60", body(TS, NOW))
    fake.fail_bodies.add(url)
    await _run(hass, c)
    assert c.last_update_success and c.data["typhoons"] == []
    fake.fail_bodies.clear()
    await _run(hass, c)
    assert [e.data["kind"] for e in events].count("formed") == 1


async def test_without_location(hass):
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - H, center=NEAR))
    fake.add("VPTA50", VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC1725</EventID>"))
    now = {"now": NOW}
    c = _coord(hass, fake, now, loc=_Loc(fail=True))
    await _run(hass, c)
    assert c.last_update_success
    assert c.data["in_storm"] is None
    assert c.data["nearest"] is None
    assert c.data["prob_5d"] == 96


async def test_prob_uses_class15(hass, setup_typhoon_entry):
    entry, yfake, ynow = await setup_typhoon_entry()
    yfake.add("VPTW60", body(STORM, ynow["now"] - H, center=FAR))
    yfake.add("VPTA50", VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC1725</EventID>"))
    await entry.runtime_data.typhoon.async_refresh()
    assert entry.runtime_data.typhoon.data["prob_5d"] == 96  # 440020（class15）、class10 440010 なら 94


async def test_typhoon_failure_keeps_entry_loaded(hass, setup_typhoon_entry):
    entry, yfake, _ = await setup_typhoon_entry()
    yfake.fail_feeds.add("https://www.data.jma.go.jp/developer/xml/feed/extra_l.xml")
    await entry.runtime_data.typhoon.async_refresh()
    assert entry.state is ConfigEntryState.LOADED
    assert not entry.runtime_data.typhoon.last_update_success


async def test_first_body_failure_no_stale_formed(hass):
    """起動時に本文が取れなかった、すでにある台風で、あとから formed を出さない。"""
    events = async_capture_events(hass, EVENT_TYPHOON)
    fake = TyphoonFake()
    url = fake.add("VPTW60", body(TS, NOW - H))
    fake.fail_bodies.add(url)
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    fake.fail_bodies.clear()
    await _run(hass, c)
    await _run(hass, c)
    assert c.data["typhoons"] and events == []


async def test_old_reports_not_fetched(hass):
    """12 時間より前にフィードに載った報は取らない（終わった扱い）。"""
    fake = TyphoonFake()
    old = fake.add("VPTW60", body(STORM, NOW - 13 * H), when=NOW - 13 * H)
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert old not in fake.calls


async def test_vpta_newest_only(hass):
    """確率の報は台風ごとに新しいものから取り、見つかったら古いものは取らない。"""
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - H, center=FAR))
    vp = VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC1725</EventID>")
    older = fake.add("VPTA50", vp, when=NOW - 3 * H)
    newer = fake.add("VPTA50", vp.replace("2021-03-19T16:55:00+09:00", "2021-03-19T19:55:00+09:00"), when=NOW - H)
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert newer in fake.calls and older not in fake.calls
    assert c.data["prob_5d"] == 96
