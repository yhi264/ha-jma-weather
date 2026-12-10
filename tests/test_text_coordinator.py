"""文章の気象情報のコーディネーター（JmaTextCoordinator）の試験。一覧と本文は固定データから作る。"""
import copy
import datetime as dt
import json
import pathlib

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.jma_weather.const import EVENT_TEXT, TEXT_BODY_URL, TEXT_INDEX_URL
from custom_components.jma_weather.area import AREA_URL
from custom_components.jma_weather.coordinator import JmaTextCoordinator

FX = pathlib.Path(__file__).parent / "fixtures"
ROWS = json.loads((FX / "information_min.json").read_text())
AREA = {"centers": {"010900": {"name": "九州北部地方（山口県を含む）",
                               "children": ["400000", "440000"]}}}
VPFJ51 = (FX / "vpfj51_440000.xml").read_text()
VPBS50 = (FX / "vpbs50_440000.xml").read_text()
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 6, 9, 0, tzinfo=JST)


class TextFake:
    def __init__(self):
        self.rows = copy.deepcopy(ROWS)
        self.fail_index = False
        self.fail_bodies: set[str] = set()
        self.calls: list[str] = []

    async def json(self, url):
        self.calls.append(url)
        if url == AREA_URL:
            return AREA
        assert url.startswith(TEXT_INDEX_URL.split("?")[0]), url
        if self.fail_index:
            raise OSError("down")
        return copy.deepcopy(self.rows)

    async def text(self, url):
        self.calls.append(url)
        name = url.rsplit("/", 1)[-1].removesuffix(".xml")
        if name in self.fail_bodies:
            raise OSError("down")
        return VPBS50 if "_VPBS50_" in name else VPFJ51

    def add(self, header="VPFJ51", minutes=1, title="大分県気象解説情報（大雨）"):
        base = next(r for r in ROWS if r.get("header") == header)
        t = NOW + dt.timedelta(minutes=minutes)
        name = t.astimezone(dt.UTC).strftime("%Y%m%d%H%M%S") + f"_0_{header}_{base['areaCode']}"
        row = {**copy.deepcopy(base), "jsonName": name, "headTitle": title,
               "reportDatetime": t.isoformat()}
        self.rows.append(row)
        return name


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
