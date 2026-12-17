"""指定河川洪水予報のコーディネーター（JmaKozuiCoordinator）の試験。電文は 12/6 の本番の写し。"""
import datetime as dt

from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import EVENT_KOZUI
from custom_components.jma_weather.coordinator import JmaKozuiCoordinator

from kozui_fake import CHIKUGO, LONG, NOW, ROKKAKU, KozuiFake, read, rewrite

OITA_OFFICE = "440000"  # 大分県（筑後川は対象、六角川は佐賀県だけ）


def _coord(hass, fake, office=OITA_OFFICE, rivers=None, now=NOW):
    c = JmaKozuiCoordinator(hass, None, office, "4420100", "試験市", rivers or [])
    c._fetch_text = fake.text
    clock = {"now": now}
    c._now = lambda: clock["now"]
    c._feed_ttl = 0.0
    c._clock = clock
    return c


async def _run(hass, c):
    await c.async_refresh()
    await hass.async_block_till_done()


def _lv3_chikugo(rdt="2026-12-06T20:20:20+09:00", serial=3):
    return rewrite(read("vxko_lv2_chikugo.xml"), rdt=rdt, serial=serial, kind=("30", "レベル３氾濫警報"))


async def test_prefecture_mode(hass):
    fake = KozuiFake()
    fake.add("vxko_lv3_rokkaku.xml", office="410000")
    fake.add("vxko_lv2_chikugo.xml")
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.last_update_success
    assert [r["code"] for r in c.data["rivers"]] == [CHIKUGO]
    assert c.data["level"] == 2
    assert c.data["mode"] == "prefecture"
    assert c.data["watched"] == []
    assert c.data["rivers"][0]["name"] == "筑後川上中流部"
    assert c.data["rivers"][0]["report_datetime"] == "2026-12-06T18:20:20+09:00"


async def test_selected_mode(hass):
    fake = KozuiFake()
    fake.add("vxko_lv3_rokkaku.xml", office="410000")
    fake.add("vxko_lv2_chikugo.xml")
    c = _coord(hass, fake, rivers=[ROKKAKU])
    await _run(hass, c)
    assert [r["code"] for r in c.data["rivers"]] == [ROKKAKU]
    assert c.data["level"] == 3
    assert c.data["mode"] == "selected"
    assert c.data["watched"] == ["六角川"]


async def test_latest_per_river(hass):
    fake = KozuiFake()
    fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    fake.add("vxko_release_chikugo.xml")
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["rivers"] == []
    assert c.data["level"] == 0


async def test_max_age(hass):
    fake = KozuiFake()
    url = fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=49))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["rivers"] == []
    assert url not in fake.calls


async def test_no_events_on_first_fetch(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=1))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert events == []
    fake.add(text=_lv3_chikugo())
    await _run(hass, c)
    assert len(events) == 1
    await _run(hass, c)
    assert len(events) == 1


async def test_event_payload(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=1))
    c = _coord(hass, fake)
    await _run(hass, c)  # first fetch: Lv2 is known but not fired
    fake.add(text=_lv3_chikugo())
    await _run(hass, c)
    assert len(events) == 1
    d = events[0].data
    assert d["level"] == 3
    assert d["previous"] == 2
    assert d["direction"] == "up"
    assert d["river_code"] == CHIKUGO
    assert d["river_name"] == "筑後川上中流部"
    assert d["kind_code"] == "30"
    assert d["kind"] == "レベル３氾濫警報"
    assert d["info_type"] == "発表"
    assert d["headline"].startswith("【警戒レベル２情報［洪水］】")
    assert d["report_datetime"] == "2026-12-06T20:20:20+09:00"
    assert d["class20_code"] == "4420100"
    assert d["area_name"] == "試験市"
    assert d["mode"] == "prefecture"
    assert "condition" in d


async def test_release_event(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["level"] == 2
    fake.add("vxko_release_chikugo.xml")
    await _run(hass, c)
    assert c.data["rivers"] == []
    assert len(events) == 1
    d = events[0].data
    assert (d["level"], d["previous"], d["direction"]) == (0, 2, "down")


async def test_cancel(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add(text=_lv3_chikugo(), when=NOW - dt.timedelta(hours=2))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["level"] == 3
    # a cancellation keeps the cancelled kind (Lv3) in its head
    fake.add(text=rewrite(_lv3_chikugo(rdt="2026-12-06T21:00:00+09:00", serial=4), info_type="取消"))
    await _run(hass, c)
    assert c.data["rivers"] == []
    d = events[0].data
    assert (d["level"], d["previous"], d["direction"], d["info_type"]) == (0, 3, "down", "取消")


async def test_correction_same_time(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add(text=_lv3_chikugo(), when=NOW - dt.timedelta(hours=2))
    c = _coord(hass, fake)
    await _run(hass, c)
    fake.add(text=rewrite(_lv3_chikugo(), info_type="訂正", kind=("40", "レベル４氾濫危険警報")),
             when=NOW - dt.timedelta(hours=1))
    await _run(hass, c)
    assert c.data["level"] == 4
    assert len(events) == 1
    assert events[0].data["info_type"] == "訂正"
    assert events[0].data["level"] == 4


async def test_suppressed_body_failure(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    url = fake.add(text=_lv3_chikugo(), when=NOW - dt.timedelta(hours=1))
    fake.fail_bodies.add(url)
    c = _coord(hass, fake)
    await _run(hass, c)
    fake.fail_bodies.clear()
    await _run(hass, c)
    assert c.data["level"] == 3
    assert events == []


async def test_transient_body_failure(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    c = _coord(hass, fake)
    await _run(hass, c)
    url = fake.add(text=_lv3_chikugo())
    fake.fail_bodies.add(url)
    await _run(hass, c)
    assert events == []
    fake.fail_bodies.clear()
    await _run(hass, c)
    assert len(events) == 1
    await _run(hass, c)
    assert len(events) == 1


async def test_failure_then_success_no_events(hass):
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    c = _coord(hass, fake)
    await _run(hass, c)
    fake.fail_feed = True
    await _run(hass, c)
    assert not c.last_update_success
    fake.fail_feed = False
    fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(minutes=30))
    await _run(hass, c)
    assert events == []
    fake.add(text=_lv3_chikugo())
    await _run(hass, c)
    assert len(events) == 1


async def test_long_feed_only_on_gap(hass):
    fake = KozuiFake()
    fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert fake.calls.count(LONG) == 1
    # the short feed still reaches back before the last success: no gap
    c._clock["now"] = NOW + dt.timedelta(minutes=2)
    await _run(hass, c)
    assert fake.calls.count(LONG) == 1
    # the short feed now starts after the last success: a gap
    fake.short_from = NOW + dt.timedelta(minutes=3)
    fake.add(text=_lv3_chikugo(), when=NOW + dt.timedelta(minutes=3))
    c._clock["now"] = NOW + dt.timedelta(minutes=4)
    await _run(hass, c)
    assert fake.calls.count(LONG) == 2
    # right after a failure the long feed is read too
    fake.fail_feed = True
    await _run(hass, c)
    fake.fail_feed = False
    fake.short_from = None
    n = fake.calls.count(LONG)
    await _run(hass, c)
    assert fake.calls.count(LONG) == n + 1


async def test_feed_failure_raises(hass):
    fake = KozuiFake()
    fake.fail_feed = True
    c = _coord(hass, fake)
    await _run(hass, c)
    assert not c.last_update_success


async def test_state_persists_beyond_short_feed(hass):
    """I1: a river whose last bulletin is only in the long feed stays active on short-feed runs."""
    fake = KozuiFake()
    fake.add(text=_lv3_chikugo(), when=NOW - dt.timedelta(hours=12))
    fake.short_from = NOW - dt.timedelta(hours=10)
    fake.add("vxko_lv3_rokkaku.xml", office="410000", when=NOW - dt.timedelta(hours=1))  # keeps the short feed non-empty
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["level"] == 3
    c._clock["now"] = NOW + dt.timedelta(minutes=2)
    await _run(hass, c)
    assert c.data["level"] == 3
    assert [r["code"] for r in c.data["rivers"]] == [CHIKUGO]


async def test_previous_resets_after_max_age(hass):
    """I2: a river that aged out without a release starts again from 0."""
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add(text=_lv3_chikugo(), when=NOW - dt.timedelta(hours=1))
    c = _coord(hass, fake)
    await _run(hass, c)
    later = NOW + dt.timedelta(hours=49)
    c._clock["now"] = later
    fake.short_from = later - dt.timedelta(hours=10)
    fake.add(text=rewrite(read("vxko_lv2_chikugo.xml"), rdt=later.isoformat(), serial=9),
             when=later - dt.timedelta(minutes=1))
    await _run(hass, c)
    assert c.data["level"] == 2
    d = events[-1].data
    assert (d["level"], d["previous"], d["direction"]) == (2, 0, "up")


async def test_bodies_fetched_concurrently(hass):
    """I3: bodies are fetched in parallel, not one by one."""
    import asyncio

    fake = KozuiFake()
    for i in range(8):
        fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(minutes=i + 1))
    inflight = {"now": 0, "max": 0}
    plain = fake.text

    async def slow(url):
        if "/data/" not in url:
            return await plain(url)
        inflight["now"] += 1
        inflight["max"] = max(inflight["max"], inflight["now"])
        await asyncio.sleep(0.01)
        inflight["now"] -= 1
        return await plain(url)

    c = _coord(hass, fake)
    c._fetch_text = slow
    await _run(hass, c)
    assert inflight["max"] > 1


async def test_old_bodies_leave_shared_cache(hass):
    """I3: parsed bodies older than the window are dropped from the shared cache."""
    from custom_components.jma_weather.const import DOMAIN

    fake = KozuiFake()
    url = fake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=1))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert url in hass.data[DOMAIN]["tables"]
    c._clock["now"] = NOW + dt.timedelta(hours=49)
    await _run(hass, c)
    assert url not in hass.data[DOMAIN]["tables"]


async def test_empty_short_feed_no_long(hass):
    from kozui_fake import LONG
    from custom_components.jma_weather.const import KOZUI_SHORT_SPAN_H

    fake = KozuiFake()
    c = _coord(hass, fake)
    await _run(hass, c)
    assert fake.calls.count(LONG) == 1
    for i in (1, 2):
        c._clock["now"] = NOW + dt.timedelta(minutes=2 * i)
        await _run(hass, c)
    assert fake.calls.count(LONG) == 1
    c._clock["now"] = NOW + dt.timedelta(hours=KOZUI_SHORT_SPAN_H + 1)
    await _run(hass, c)
    assert fake.calls.count(LONG) == 2


async def test_cancel_without_offices(hass):
    """H1: an office-less cancellation still clears a river this location tracks."""
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    fake.add(text=_lv3_chikugo(rdt="2026-12-06T20:20:20+09:00", serial=3), when=NOW - dt.timedelta(hours=2))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["level"] == 3
    fake.add(text=rewrite(_lv3_chikugo(rdt="2026-12-06T21:00:00+09:00", serial=4),
                          info_type="取消", drop_offices=True))
    await _run(hass, c)
    assert c.data["rivers"] == []
    assert len(events) == 1
    d = events[0].data
    assert (d["level"], d["previous"], d["direction"], d["info_type"]) == (0, 3, "down", "取消")


async def test_cancel_without_offices_same_batch(hass):
    """H1: the cancellation arriving in the same batch as its original still matches."""
    fake = KozuiFake()
    fake.add(text=_lv3_chikugo(rdt="2026-12-06T20:20:20+09:00", serial=3), when=NOW - dt.timedelta(hours=2))
    fake.add(text=rewrite(_lv3_chikugo(rdt="2026-12-06T21:00:00+09:00", serial=4),
                          info_type="取消", drop_offices=True), when=NOW - dt.timedelta(hours=1))
    c = _coord(hass, fake)
    await _run(hass, c)
    assert c.data["rivers"] == []


async def test_cancel_without_offices_other_river_ignored(hass):
    """H1: a cancellation of a river this office does not watch stays ignored."""
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    c = _coord(hass, fake)
    await _run(hass, c)
    fake.add(text=rewrite(read("vxko_lv3_rokkaku.xml"), info_type="取消", drop_offices=True), office="410000")
    await _run(hass, c)
    assert events == []
    assert c.data["rivers"] == []


async def test_late_old_report_not_fired(hass):
    """H2: an old bulletin fetched late does not fire after a newer level's event."""
    events = async_capture_events(hass, EVENT_KOZUI)
    fake = KozuiFake()
    c = _coord(hass, fake)
    await _run(hass, c)
    old = fake.add(text=_lv3_chikugo(rdt="2026-12-06T20:20:20+09:00", serial=3))
    fake.add(text=rewrite(read("vxko_lv2_chikugo.xml"), rdt="2026-12-06T21:00:00+09:00", serial=4,
                          kind=("40", "レベル４氾濫危険警報")))
    fake.fail_bodies.add(old)
    await _run(hass, c)
    assert len(events) == 1
    assert events[0].data["level"] == 4
    fake.fail_bodies.clear()
    await _run(hass, c)
    assert len(events) == 1
    assert c.data["level"] == 4
