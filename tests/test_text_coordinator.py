"""文章の気象情報のコーディネーター（JmaTextCoordinator）の試験。一覧と本文は固定データから作る。"""
import datetime as dt

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import EVENT_TEXT
from custom_components.jma_weather.coordinator import JmaTextCoordinator

from text_fake import NOW, ROWS, TextFake

JST = dt.timezone(dt.timedelta(hours=9))


def _coord(hass, fake, now=NOW, class10="440010"):
    c = JmaTextCoordinator(hass, None, "440000", class10, "4420600", "臼杵市")
    c._fetch_json = fake.json
    c._fetch_text = fake.text
    c._now = lambda: now
    c._index_ttl = 0.0
    return c


async def test_states_from_index(hass):
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["pref"]["row"]["jsonName"] == "20261205203725_0_VPFJ51_440000"
    assert c.data["pref"]["title"] == "大分県気象解説情報（大雨・落雷・突風）"  # from the body
    assert c.data["pref"]["tags"] == ["大雨", "落雷", "突風"]
    assert c.data["region"]["row"]["jsonName"] == "20261205203047_0_VPCJ51_010900"
    assert c.data["region"]["headline"]  # body fetched under the editorial office's code
    assert any(u.endswith("20261205203047_0_VPCJ51_400000.xml") for u in fake.calls)
    assert c.data["senjo"]["active"] is False


async def test_no_events_on_first_fetch(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    c = _coord(hass, TextFake())
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events == []


async def test_new_report_fires_once(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    fake.add(minutes=5)
    await c.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1
    e = events[0].data
    assert e["kind"] == "pref" and e["class20_code"] == "4420600" and e["area_name"] == "臼杵市"
    assert e["title"] == "大分県気象解説情報（大雨・落雷・突風）"
    assert e["tags"] == ["大雨", "落雷", "突風"] and e["headline"] and e["report_datetime"]
    assert "targets_location" not in e
    await c.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_no_event_after_failure(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    fake.fail_index = True
    await c.async_refresh()
    assert c.last_update_success is False
    fake.fail_index = False
    fake.add(minutes=5)
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events == []
    fake.add(minutes=10)
    await c.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_body_failure_retried(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    a = fake.add(minutes=5)
    fake.add(header="VPCJ51", minutes=6, title="九州北部地方（山口県を含む）気象解説情報（大雨）")
    fake.fail_bodies = {a}
    await c.async_refresh()
    await hass.async_block_till_done()
    assert [e.data["kind"] for e in events] == ["region"]
    fake.fail_bodies = set()
    await c.async_refresh()
    await hass.async_block_till_done()
    assert [e.data["kind"] for e in events] == ["region", "pref"]


async def test_sokuho_targets_location(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    c = _coord(hass, fake, class10="440020")
    await c.async_refresh()
    fake.add(header="VPBS50", minutes=5, title="大分県気象防災速報（線状降水帯直前予測）")
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events[-1].data["kind"] == "sokuho" and events[-1].data["targets_location"] is True
    c2 = _coord(hass, fake, class10="440010")
    await c2.async_refresh()
    fake.add(header="VPBS50", minutes=7, title="大分県気象防災速報（線状降水帯直前予測）")
    await c2.async_refresh()
    await hass.async_block_till_done()
    assert events[-1].data["targets_location"] is False


async def test_senjo_state(hass):
    fake = TextFake()
    c = _coord(hass, fake, now=dt.datetime(2026, 12, 6, 10, 0, tzinfo=JST), class10="440020")
    await c.async_refresh()
    s = c.data["senjo"]
    assert s["active"] is True
    assert s["until"] == dt.datetime(2026, 12, 6, 1, 10, tzinfo=dt.UTC)
    assert s["headline"] and s["report_datetime"] == "2026-12-06T07:28:00+09:00"


async def test_text_failure_keeps_entry_loaded(hass, setup_forecast_entry):
    entry = await setup_forecast_entry(dt.datetime(2026, 12, 9, 18, 0, tzinfo=JST))
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.text.last_update_success is False
    assert hass.states.get("sensor.jma_weather_1310100_warnings") is not None


async def test_body_failed_while_suppressed_never_fires(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    fake.fail_bodies = {"20261205203725_0_VPFJ51_440000"}
    c = _coord(hass, fake)
    await c.async_refresh()  # first fetch: suppressed, one body fails
    fake.fail_bodies = set()
    await c.async_refresh()  # body arrives now: still must not fire
    await hass.async_block_till_done()
    assert events == []
    assert c.data["pref"]["headline"]  # but it is shown


async def test_empty_or_bad_index_does_not_replay_week(hass):
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    good = fake.rows
    fake.rows = []
    await c.async_refresh()
    fake.rows = good
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events == []
    fake.rows = {"error": "x"}
    await c.async_refresh()
    assert c.last_update_success is False


async def test_first_fetch_fetches_only_display_bodies(hass):
    """最初の回は表示する行（府県・地方・線状降水帯）の本文だけを取る。"""
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    bodies = [u for u in fake.calls if "/developer/xml/data/" in u]
    assert len(bodies) <= 4
    assert c.data["pref"]["headline"] and c.data["region"]["headline"]


async def test_body_gives_up_and_warns(hass, caplog):
    """取れない本文は 3 回目に 1 度だけ警告し、6 回であきらめる。後で取れても流さず、取りにも行かない。"""
    events = async_capture_events(hass, EVENT_TEXT)
    fake = TextFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    a = fake.add(minutes=5)
    fake.fail_bodies = {a}
    for _ in range(6):
        await c.async_refresh()
    await hass.async_block_till_done()
    warns = [r for r in caplog.records if r.levelname == "WARNING" and a in r.getMessage()]
    assert len(warns) == 1
    assert events == []
    fake.fail_bodies = set()
    fake.calls.clear()
    await c.async_refresh()
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events == []
    assert not any(a in u for u in fake.calls)
