"""ナウキャストのコーディネーター（JmaNowcastCoordinator）の試験。タイルは試験の中で合成する。"""
import datetime as dt
import logging

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import EVENT_NOWCAST
from custom_components.jma_weather.coordinator import JmaNowcastCoordinator

from custom_components.jma_weather.nowcast_parse import tile_pixel

from nowcast_fake import B0, OITA, OITA_STATION, Fake

JST = dt.timezone(dt.timedelta(hours=9))


def _coord(hass, fake, location=None, threshold=1.0):
    c = JmaNowcastCoordinator(hass, None, "440000", "440010", "4420100", "大分市", "auto",
                              location=location, threshold=threshold)
    c._fetch_json = fake.json
    c._fetch_tile = fake.tile
    c._times_ttl = 0  # tests do not advance time.monotonic
    c._now = lambda: fake.base.astimezone(JST) + dt.timedelta(minutes=2)
    return c


async def test_location_from_amedas(hass):
    fake = Fake(OITA_STATION)
    c = _coord(hass, fake)
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["location_source"] == "amedas:大分"


async def test_location_option(hass):
    fake = Fake(OITA)
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.data["location_source"] == "option"


async def test_rain_summary(hass):
    fake = Fake(OITA)
    fake.rain = {20: (160, 210, 255)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    r = c.data["rain"]
    assert r["now"] == (0.0, "0")
    assert r["start_in"] == 20
    assert r["max"] == (1.0, "1–5")
    assert r["any"] is True and r["missing"] is False
    assert r["basetime"] == B0.astimezone(JST)


async def test_thunder_summary(hass):
    fake = Fake(OITA)
    fake.thunder = {30: (255, 170, 0)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    t = c.data["thunder"]
    assert t["now"] == 0 and t["max"] == 2
    assert t["max_at"] == (B0 + dt.timedelta(minutes=30)).astimezone(JST)
    assert c.data["tornado"]["max"] == 0


async def test_nd_makes_unknown(hass):
    events = async_capture_events(hass, EVENT_NOWCAST)
    fake = Fake(OITA)
    fake.nd = {"hrpns_nd": (128, 128, 128)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    fake.step()
    fake.rain = {10: (255, 40, 0)}
    await c.async_refresh()
    r = c.data["rain"]
    assert r["missing"] is True and r["now"] is None and r["any"] is None
    assert events == []


async def test_stale_makes_unknown(hass):
    fake = Fake(OITA)
    fake.rain = {0: (160, 210, 255)}
    c = _coord(hass, fake, location=OITA)
    c._now = lambda: B0.astimezone(JST) + dt.timedelta(minutes=40)
    await c.async_refresh()
    assert c.data["rain"]["missing"] is True
    assert c.data["rain"]["now"] is None


async def test_now_tile_failure_fails_update(hass):
    fake = Fake(OITA)
    fake.none_tiles = {("hrpns", 0)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.last_update_success is False


async def test_forecast_tile_missing_ok(hass):
    fake = Fake(OITA)
    fake.none_tiles = {("hrpns", 25)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["rain"]["complete"] is False


async def test_same_basetime_no_refetch(hass):
    fake = Fake(OITA)
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    n = len(fake.tile_calls())
    assert n > 0
    await c.async_refresh()
    assert len(fake.tile_calls()) == n


async def test_no_event_first_and_after_failure(hass):
    events = async_capture_events(hass, EVENT_NOWCAST)
    fake = Fake(OITA)
    fake.rain = {20: (160, 210, 255)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()  # first: no event
    fake.step()
    await c.async_refresh()  # still predicted: no event
    assert [e for e in events if e.data["kind"] == "rain_approaching"] == []
    fake.rain = {}
    for _ in range(4):  # 20 minutes without the condition
        fake.step()
        await c.async_refresh()
    fake.fail = True
    fake.step()
    await c.async_refresh()
    assert c.last_update_success is False
    fake.fail = False
    fake.rain = {20: (160, 210, 255)}
    fake.step()
    await c.async_refresh()  # right after failure: no event
    assert [e for e in events if e.data["kind"] == "rain_approaching"] == []
    fake.rain = {}
    for _ in range(4):
        fake.step()
        await c.async_refresh()
    fake.rain = {20: (160, 210, 255)}
    fake.step()
    await c.async_refresh()
    rain = [e for e in events if e.data["kind"] == "rain_approaching"]
    assert len(rain) == 1
    d = rain[0].data
    assert d["class20_code"] == "4420100" and d["area_name"] == "大分市"
    assert d["minutes"] == 20 and d["max_mm_h"] == 1.0 and d["max_range"] == "1–5"
    assert d["basetime"] == fake.base.astimezone(JST).isoformat()


async def test_heavy_and_thunder_events(hass):
    events = async_capture_events(hass, EVENT_NOWCAST)
    fake = Fake(OITA)
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    fake.step(10)
    fake.rain = {10: (255, 40, 0)}
    fake.thunder = {20: (255, 40, 0)}
    await c.async_refresh()
    kinds = {e.data["kind"]: e.data for e in events}
    assert kinds["heavy_rain_approaching"]["max_mm_h"] == 50.0
    assert kinds["heavy_rain_approaching"]["minutes"] == 10
    assert kinds["rain_approaching"]["minutes"] == 10
    assert kinds["thunder_approaching"]["level"] == 3
    assert kinds["thunder_approaching"]["minutes"] == 20
    assert "tornado_approaching" not in kinds


async def test_heavy_rain_now_counts(hass):
    events = async_capture_events(hass, EVENT_NOWCAST)
    fake = Fake(OITA)
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    fake.step()
    fake.rain = {0: (255, 153, 0)}
    await c.async_refresh()
    kinds = {e.data["kind"]: e.data for e in events}
    assert kinds["heavy_rain_approaching"]["minutes"] == 0
    assert "rain_approaching" not in kinds  # already raining


async def test_nowcast_failure_keeps_entry_loaded(hass, setup_forecast_entry):
    entry = await setup_forecast_entry(dt.datetime(2026, 12, 9, 18, 0, tzinfo=JST))
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.nowcast.last_update_success is False
    assert hass.states.get("sensor.jma_weather_1310100_warnings") is not None


async def test_stale_when_times_stop(hass):
    """時刻の一覧が止まって basetime が変わらなくても、30 分を超えたら unknown にする。"""
    fake = Fake(OITA)
    fake.rain = {20: (160, 210, 255)}
    fake.thunder = {20: (255, 170, 0)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.data["rain"]["missing"] is False
    c._now = lambda: B0.astimezone(JST) + dt.timedelta(hours=3)
    await c.async_refresh()
    assert c.data["rain"]["missing"] is True and c.data["rain"]["any"] is None
    assert c.data["thunder"]["missing"] is True and c.data["thunder"]["max"] is None


async def test_unknown_now_colour_rain_is_missing_not_failure(hass):
    fake = Fake(OITA)
    fake.rain = {0: (0, 128, 0)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["rain"]["missing"] is True and c.data["rain"]["now"] is None


async def test_unknown_now_colour_thunder_is_missing(hass):
    fake = Fake(OITA)
    fake.thunder = {0: (255, 170, 0)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.data["thunder"]["now"] == 2
    fake.step(10)
    fake.thunder = {0: (0, 128, 0)}
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["thunder"]["missing"] is True and c.data["thunder"]["now"] is None


def _no_tile_in_log(caplog, c, fake):
    x, y, *_ = tile_pixel(*OITA, 10)
    assert f"/{x}/{y}." not in caplog.text
    assert f"/{x}/{y}" not in caplog.text
    assert "HTTP 403" in caplog.text
    if c.last_exception is not None:
        assert f"/{x}/{y}" not in str(c.last_exception)
        assert c.last_exception.__cause__ is None


async def test_tile_http_error_log_has_no_tile(hass, caplog):
    """雨のタイルが 403 でも、ログ（DEBUG・例外の連鎖を含む）にタイルの x/y が出ない。"""
    fake = Fake(OITA)
    fake.http_status = 403
    fake.fail_elements = {"hrpns"}
    c = _coord(hass, fake, location=OITA)
    with caplog.at_level(logging.DEBUG):
        await c.async_refresh()
    assert not c.last_update_success
    _no_tile_in_log(caplog, c, fake)


async def test_thunder_tile_http_error_log_has_no_tile(hass, caplog):
    """雷だけ 403 のときも同じ。雨は取れる。"""
    fake = Fake(OITA)
    fake.http_status = 403
    fake.fail_elements = {"thns"}
    c = _coord(hass, fake, location=OITA)
    with caplog.at_level(logging.DEBUG):
        await c.async_refresh()
    assert c.last_update_success
    _no_tile_in_log(caplog, c, fake)


async def test_no_event_when_first_fetch_stale(hass):
    events = async_capture_events(hass, EVENT_NOWCAST)
    fake = Fake(OITA)
    fake.rain = {20: (160, 210, 255)}
    c = _coord(hass, fake, location=OITA)
    c._now = lambda: fake.base.astimezone(JST) + dt.timedelta(hours=3)  # first round: stale
    await c.async_refresh()
    assert c.data["rain"]["missing"] is True
    c._now = lambda: fake.base.astimezone(JST) + dt.timedelta(minutes=2)
    fake.step()
    await c.async_refresh()  # first good round: state only
    assert [e for e in events if e.data["kind"] == "rain_approaching"] == []
    fake.rain = {}
    for _ in range(4):
        fake.step()
        await c.async_refresh()
    fake.rain = {20: (160, 210, 255)}
    fake.step()
    await c.async_refresh()
    assert len([e for e in events if e.data["kind"] == "rain_approaching"]) == 1


async def test_no_thunder_event_right_after_thunder_failure(hass):
    events = async_capture_events(hass, EVENT_NOWCAST)
    fake = Fake(OITA)
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    for _ in range(2):  # next N3 base (10 minutes)
        fake.step()
    await c.async_refresh()
    fake.fail_elements = {"thns"}
    for _ in range(2):
        fake.step()
    await c.async_refresh()
    assert c.last_update_success is True
    fake.fail_elements = set()
    fake.thunder = {20: (255, 170, 0)}
    fake.rain = {20: (160, 210, 255)}
    for _ in range(2):
        fake.step()
    await c.async_refresh()  # thunder recovers: state only; rain flows
    assert [e for e in events if e.data["kind"] == "thunder_approaching"] == []
    assert len([e for e in events if e.data["kind"] == "rain_approaching"]) == 1


async def test_times_shared_between_locations(hass):
    fake = Fake(OITA)
    a = _coord(hass, fake, location=OITA)
    b = _coord(hass, fake, location=OITA)
    a._times_ttl = b._times_ttl = 60
    await a.async_refresh()
    await b.async_refresh()
    assert a.last_update_success and b.last_update_success
    assert len([u for u in fake.calls if u.endswith("targetTimes_N1.json")]) == 1


async def test_n1_newer_than_n2_uses_n2_base(hass):
    fake = Fake(OITA)
    fake.n1_lead = 5
    fake.rain = {20: (160, 210, 255)}
    c = _coord(hass, fake, location=OITA)
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["rain"]["basetime"] == fake.base.astimezone(JST)
    assert any(f"/{fake.base.strftime('%Y%m%d%H%M%S')}/" in u for u in fake.tile_calls())
