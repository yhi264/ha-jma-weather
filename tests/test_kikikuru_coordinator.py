"""キキクルのコーディネーター（JmaKikikuruCoordinator）の試験。データは試験の中で合成する。"""
import datetime as dt
import logging

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import EVENT_KIKIKURU
from custom_components.jma_weather.coordinator import JmaKikikuruCoordinator
from custom_components.jma_weather.nowcast_parse import tile_pixel

from kikikuru_fake import B0, OITA, KikikuruFake, offset

JST = dt.timezone(dt.timedelta(hours=9))


class _Nowcast:
    async def async_location(self):
        return OITA, "option"


def _coord(hass, fake, radius=2.0):
    c = JmaKikikuruCoordinator(hass, None, "4420100", "大分市", _Nowcast(), radius_km=radius)
    c._fetch_json = fake.json
    c._fetch_tile = fake.tile
    c._times_ttl = 0  # tests do not advance time.monotonic
    c._now = lambda: fake.base.astimezone(JST) + dt.timedelta(minutes=3)
    return c


def _line(north_km, half_km=0.3):
    return [offset(*OITA, north_km, -half_km), offset(*OITA, north_km, half_km)]


def _advance(fake, minutes=10):
    fake.base = fake.base + dt.timedelta(minutes=minutes)


async def test_levels_from_tiles(hass):
    fake = KikikuruFake()
    fake.land = (255, 40, 0)
    fake.flood = [(3, _line(1.0)), (4, _line(5.0))]
    fake.river = [({"level": 4, "fcstAreaNameJP": "〇〇川上流"}, _line(1.0))]
    fake.river_nation = [({"level": 2, "fcstAreaNameJP": "△△川"}, _line(1.5)),
                         ({"level": 5, "fcstAreaNameJP": "遠い川"}, _line(8.0))]
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.last_update_success
    d = c.data
    assert d["location_source"] == "option"
    assert d["basetime"] == B0.astimezone(JST)
    assert d["land"]["level"] == 2
    assert d["inund"]["level"] == 0
    assert d["flood"]["level"] == 3
    assert d["river"]["level"] == 4
    assert d["river"]["areas"] == ["〇〇川上流", "△△川"]


async def test_neighbour_404_is_zero(hass):
    fake = KikikuruFake()
    x, y, _, _ = tile_pixel(*OITA, 10)
    c = _coord(hass, fake, radius=12.0)  # crosses into the neighbouring tiles
    from custom_components.jma_weather.kikikuru_parse import tiles_for_radius
    others = [t for t in tiles_for_radius(*OITA, 12.0, 10) if t != (x, y)]
    assert others
    for tx, ty in others:
        fake.none_tiles.add(("flood", tx, ty))
    await c.async_refresh()
    assert c.data["flood"]["level"] == 0


async def test_point_tile_404_unknown(hass):
    fake = KikikuruFake()
    x, y, _, _ = tile_pixel(*OITA, 10)
    fake.none_tiles |= {("flood", x, y), ("land", x, y)}
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["flood"]["level"] is None
    assert c.data["land"]["level"] is None
    assert c.data["inund"]["level"] == 0


async def test_unknown_colour_unknown(hass, caplog):
    fake = KikikuruFake()
    fake.land = (0, 255, 0)
    c = _coord(hass, fake)
    with caplog.at_level(logging.WARNING):
        await c.async_refresh()
        _advance(fake)
        c._now = lambda: fake.base.astimezone(JST) + dt.timedelta(minutes=3)
        await c.async_refresh()
    assert c.data["land"]["level"] is None
    assert c.data["inund"]["level"] == 0
    assert sum("Unknown kikikuru colour" in r.message for r in caplog.records) == 1


async def test_stale_all_unknown(hass):
    fake = KikikuruFake()
    fake.land = (255, 40, 0)
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.data["land"]["level"] == 2
    c._now = lambda: B0.astimezone(JST) + dt.timedelta(hours=2)
    await c.async_refresh()
    for el in ("land", "inund", "flood", "river"):
        assert c.data[el]["level"] is None, el


async def test_times_failure_fails_update(hass):
    fake = KikikuruFake()
    fake.fail_times = True
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.last_update_success is False


async def _step(c, fake, **kw):
    for k, v in kw.items():
        setattr(fake, k, v)
    _advance(fake)
    c._now = lambda: fake.base.astimezone(JST) + dt.timedelta(minutes=3)
    await c.async_refresh()


async def test_events_up_down(hass):
    events = async_capture_events(hass, EVENT_KIKIKURU)
    fake = KikikuruFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events == []
    await _step(c, fake, land=(255, 40, 0))
    await hass.async_block_till_done()
    assert len(events) == 1
    e = events[0].data
    assert e["element"] == "land" and e["level"] == 2 and e["previous"] == 0
    assert e["direction"] == "up" and e["alert_level"] == 3 and e["label"] == "警戒"
    assert e["class20_code"] == "4420100" and e["area_name"] == "大分市"
    assert e["basetime"] == fake.base.astimezone(JST).isoformat()
    await _step(c, fake, land=(242, 231, 0))
    await hass.async_block_till_done()
    assert events[-1].data["direction"] == "down" and events[-1].data["level"] == 1
    await _step(c, fake, river=[({"level": 3, "fcstAreaNameJP": "A川"}, _line(0.5))])
    await hass.async_block_till_done()
    r = events[-1].data
    assert r["element"] == "river" and r["level"] == 3 and r["areas"] == ["A川"]
    assert r["label"] == "氾濫警戒" and r["alert_level"] == 3


async def test_unknown_gap_no_event(hass):
    events = async_capture_events(hass, EVENT_KIKIKURU)
    fake = KikikuruFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    await _step(c, fake, land=(0, 255, 0))  # unknown
    await _step(c, fake, land=(255, 40, 0))  # known again, different from 0
    await hass.async_block_till_done()
    assert [e for e in events if e.data["element"] == "land"] == []
    await _step(c, fake, land=(170, 0, 170))
    await hass.async_block_till_done()
    assert [e.data["level"] for e in events if e.data["element"] == "land"] == [3]


async def test_element_failure_isolated(hass):
    events = async_capture_events(hass, EVENT_KIKIKURU)
    fake = KikikuruFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    fake.fail = {"land"}
    await _step(c, fake)
    assert c.last_update_success
    assert c.data["land"]["level"] is None
    fake.fail = set()
    await _step(c, fake, land=(255, 40, 0), inund=(255, 40, 0))
    await hass.async_block_till_done()
    assert [e.data["element"] for e in events] == ["inund"]


async def test_same_basetime_no_refetch(hass):
    fake = KikikuruFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    n = len(fake.calls)
    await c.async_refresh()
    assert len(fake.calls) == n + 1  # only the time list


async def test_kikikuru_failure_keeps_entry_loaded(hass, setup_forecast_entry):
    entry = await setup_forecast_entry(dt.datetime(2026, 12, 9, 18, 0, tzinfo=JST))
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.kikikuru.last_update_success is False
    assert hass.states.get("sensor.jma_weather_1310100_warnings") is not None


async def test_no_event_after_whole_update_failure(hass):
    events = async_capture_events(hass, EVENT_KIKIKURU)
    fake = KikikuruFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    fake.fail_times = True
    await _step(c, fake)
    assert c.last_update_success is False
    fake.fail_times = False
    await _step(c, fake, land=(255, 40, 0))
    await hass.async_block_till_done()
    assert c.data["land"]["level"] == 2
    assert events == []
    await _step(c, fake, land=(170, 0, 170))
    await hass.async_block_till_done()
    assert [e.data["level"] for e in events] == [3]


async def test_numeric_string_level_counts(hass):
    fake = KikikuruFake()
    fake.river = [({"level": "4", "fcstAreaNameJP": "A川"}, _line(1.0))]
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.data["river"]["level"] == 4


async def test_non_numeric_level_unknown(hass):
    fake = KikikuruFake()
    fake.river = [({"level": "high", "fcstAreaNameJP": "A川"}, _line(1.0))]
    fake.flood = [(2, _line(1.0))]
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.data["river"]["level"] is None
    assert c.data["flood"]["level"] == 2


async def test_missing_level_feature_ignored(hass):
    fake = KikikuruFake()
    fake.river = [({"fcstAreaNameJP": "A川"}, _line(1.0))]
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.data["river"]["level"] == 0


async def test_event_river_level_one_has_no_alert_level(hass):
    events = async_capture_events(hass, EVENT_KIKIKURU)
    fake = KikikuruFake()
    c = _coord(hass, fake)
    await c.async_refresh()
    await _step(c, fake, river=[({"level": 1, "fcstAreaNameJP": "B川"}, _line(0.5))])
    await hass.async_block_till_done()
    r = events[-1].data
    assert r["level"] == 1 and r["label"] == "段階1" and r["alert_level"] is None


async def test_tile_http_error_log_has_no_tile(hass, caplog):
    """土砂のタイルが 403 でも、ログ（DEBUG・例外の連鎖を含む）にタイルの x/y が出ない。その要素は unknown。"""
    fake = KikikuruFake()
    fake.http_status = 403
    fake.fail = {"land"}
    x, y, _, _ = tile_pixel(*OITA, 10)
    c = _coord(hass, fake)
    with caplog.at_level(logging.DEBUG):
        await c.async_refresh()
    assert c.last_update_success
    assert c.data["land"]["level"] is None
    assert f"/{x}/{y}." not in caplog.text
    assert f"/{x}/{y}" not in caplog.text
    assert "HTTP 403" in caplog.text


async def test_river_geojson_shared_between_locations(hass):
    fake = KikikuruFake()
    fake.river = [({"level": 4, "fcstAreaNameJP": "〇〇川上流"}, _line(1.0))]
    a = _coord(hass, fake)
    b = _coord(hass, fake)
    await a.async_refresh()
    await b.async_refresh()
    assert a.last_update_success and b.last_update_success
    assert b.data["river"]["areas"] == ["〇〇川上流"]
    assert len([u for u in fake.calls if u.endswith("designated_river/data.geojson")]) == 1
    assert len([u for u in fake.calls if u.endswith("designated_river_nation/data.geojson")]) == 1


async def test_river_geojson_failure_not_cached(hass):
    fake = KikikuruFake()
    fake.river = [({"level": 3, "fcstAreaNameJP": "〇〇川"}, _line(1.0))]
    fake.fail = {"river"}
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.data["river"]["level"] is None
    fake.fail = set()
    c._result["river"] = c._unknown("river")
    await c.async_refresh()
    assert c.data["river"]["level"] == 3


async def test_times_shared_between_locations(hass):
    fake = KikikuruFake()
    a = _coord(hass, fake)
    b = _coord(hass, fake)
    a._times_ttl = b._times_ttl = 60
    await a.async_refresh()
    await b.async_refresh()
    assert a.last_update_success and b.last_update_success
    assert len([u for u in fake.calls if u.endswith("targetTimes.json")]) == 1
