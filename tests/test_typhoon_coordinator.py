"""台風のコーディネーター（JmaTyphoonCoordinator）の試験。報は気象庁の見本を、中心と時刻を書き換えて使う。"""
import datetime as dt
import logging
import re

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import EVENT_TYPHOON
from custom_components.jma_weather.coordinator import JmaTyphoonCoordinator

from typhoon_fake import ENDED, EXTRA, NOW, OITA, OTHER, STORM, TD, TS, VPTA, TyphoonFake, body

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
    vp = VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC2610</EventID>")
    fake.add("VPTA50", vp)
    fake.add("VPTA50", re.sub(r'(unit="%">)\d+', r"\g<1>50", vp).replace("TC2610", "TC2611"))  # every value 50
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert {t["event_id"] for t in c.data["typhoons"]} == {"TC2610", "TC2611"}
    assert c.data["prob_5d"] == 96  # max over typhoons; class15 440020（試験用の area）の値
    assert c.data["prob_24h"] == 50
    assert c.data["prob_by_typhoon"]["TC2611"] == {"24h": 50, "5d": 50}
    assert set(c.data["prob_by_typhoon"]) == {"TC2610", "TC2611"}
    fake.add("VPTW60", body(ENDED, NOW, event_id="TC2610"))  # 近い方が温帯低気圧に
    await _run(hass, c)
    assert [t["event_id"] for t in c.data["typhoons"]] == ["TC2611"]
    assert c.data["nearest"]["event_id"] == "TC2611"
    assert set(c.data["prob_by_typhoon"]) == {"TC2611"}
    assert c.data["prob_5d"] == 50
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
    # the band from the analysed storm area to the first forecast circle now reaches the point: eta is the analysis time
    assert wa[0]["eta"] == "2017-09-13T21:00:00+09:00"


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
    newer = fake.add("VPTA50", vp.replace((NOW - H).isoformat(), (NOW - H / 2).isoformat()), when=NOW - H)
    now = {"now": NOW}
    c = _coord(hass, fake, now)
    await _run(hass, c)
    assert newer in fake.calls and older not in fake.calls
    assert c.data["prob_5d"] == 96


async def test_vptw63_accepted(hass):
    fake = TyphoonFake()
    fake.add("VPTW63", body(STORM, NOW - H, event_id="TC2612", center=FAR))
    c = _coord(hass, fake, {"now": NOW})
    await _run(hass, c)
    assert [t["event_id"] for t in c.data["typhoons"]] == ["TC2612"]


async def test_correction_same_time_wins_across_feeds(hass):
    """同じ発表時刻なら、フィードの updated が新しい方（訂正報）を採る。フィードを入れ替えても同じ。"""
    orig = body(STORM, NOW - H, center=FAR)
    corr = body(STORM, NOW - H, center=NEAR).replace("<InfoType>発表</InfoType>", "<InfoType>訂正</InfoType>")
    for first, second in ((EXTRA, OTHER), (OTHER, EXTRA)):
        fake = TyphoonFake()
        fake.add("VPTW60", orig, feed=first, when=NOW - H)
        fake.add("VPTW60", corr, feed=second, when=NOW - H + dt.timedelta(minutes=5))
        c = _coord(hass, fake, {"now": NOW})
        await _run(hass, c)
        assert c.data["typhoons"][0]["center"] == NEAR


async def test_stale_vpta_dropped_by_report_time(hass):
    """フィードには新しく載っていても、本文の発表時刻が 12 時間より前の確率は捨てる。"""
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - H, center=FAR))
    fake.add("VPTA50", body(VPTA, NOW - 13 * H).replace("TC2001", "TC1725"), when=NOW - H)
    c = _coord(hass, fake, {"now": NOW})
    await _run(hass, c)
    assert c.data["prob_5d"] == 0 and c.data["prob_by_typhoon"] == {}


async def test_unparsable_vpta_time_dropped(hass):
    fake = TyphoonFake()
    fake.add("VPTW60", body(STORM, NOW - H, center=FAR))
    vp = VPTA.replace("TC2001", "TC1725").replace((NOW - H).isoformat(), "garbage")
    fake.add("VPTA50", vp, when=NOW - H)
    c = _coord(hass, fake, {"now": NOW})
    await _run(hass, c)
    assert c.data["prob_by_typhoon"] == {}


async def test_bad_report_warned_once_not_refetched(hass, caplog):
    fake = TyphoonFake()
    u = fake.add("VPTW60", "<not xml")
    c = _coord(hass, fake, {"now": NOW})
    now = {"now": NOW}
    c._now = lambda: now["now"]
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            await _run(hass, c)
            now["now"] += dt.timedelta(minutes=10)  # one scan interval per run
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1 and u.rsplit("/", 1)[-1] in warns[0].getMessage()
    assert fake.calls.count(u) <= 2
    assert u in hass.data["jma_weather"]["bad_reports"]
    fake.items.clear()  # leaves the feed -> pruned
    await _run(hass, c)
    assert u not in hass.data["jma_weather"]["bad_reports"]


async def test_repeated_fetch_failure_warned_once(hass, caplog):
    fake = TyphoonFake()
    u = fake.add("VPTW60", body(STORM, NOW - H, center=FAR))
    fake.fail_bodies.add(u)
    c = _coord(hass, fake, {"now": NOW})
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            await _run(hass, c)
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1 and u.rsplit("/", 1)[-1] in warns[0].getMessage()
    assert u not in hass.data["jma_weather"].get("bad_reports", set())
    fake.fail_bodies.clear()
    await _run(hass, c)
    assert c.data["typhoons"]  # fetch errors are retried


async def test_two_locations_same_cycle_do_not_blacklist(hass):
    """同じ周期に 2 地点が同じ報の解析に失敗しても 1 回に数える。成功で数え直す（失敗・成功・失敗でも入れない）。"""
    fake = TyphoonFake()
    u = fake.add("VPTW60", "<not xml")
    now = {"now": NOW}
    c1, c2 = _coord(hass, fake, now), _coord(hass, fake, now)
    await _run(hass, c1)
    await _run(hass, c2)  # same cycle
    bad = hass.data["jma_weather"]["bad_reports"]
    assert u not in bad
    now["now"] += dt.timedelta(minutes=10)
    fake.items[0] = (fake.items[0][0], "VPTW60", u, body(STORM, NOW, center=FAR))  # the body is now fine
    await _run(hass, c1)
    assert c1.data["typhoons"]  # success resets the count
    fake.items[0] = (fake.items[0][0], "VPTW60", u, "<not xml")
    hass.data["jma_weather"].get("tables", {}).pop(u, None)  # forget the cached success
    now["now"] += dt.timedelta(minutes=10)
    await _run(hass, c2)
    assert u not in bad
