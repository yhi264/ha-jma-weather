"""ナウキャストのコーディネーター（JmaNowcastCoordinator）の試験。タイルは試験の中で合成する。"""
import datetime as dt
import io
import json
import pathlib
import re

from homeassistant.config_entries import ConfigEntryState
from PIL import Image
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.jma_weather.const import (
    AMEDAS_TABLE_URL, EVENT_NOWCAST, FORECAST_AREA_URL,
)
from custom_components.jma_weather.coordinator import JmaNowcastCoordinator
from custom_components.jma_weather.nowcast_parse import tile_pixel

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
UTC = dt.UTC
B0 = dt.datetime(2026, 12, 10, 0, 0, tzinfo=UTC)  # 09:00 JST
OITA = (33.2382, 131.6126)
OITA_STATION = (33 + 14.1 / 60, 131 + 37.1 / 60)  # 大分 83216

TABLE = json.loads((FX / "amedastable_min.json").read_text())
FA = json.loads((FX / "forecast_area_min.json").read_text())


def _ts(t):
    return t.strftime("%Y%m%d%H%M%S")


def _png(px=None, py=None, color=None):
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    if color is not None:
        im.putpixel((px, py), (*color, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class Fake:
    """時刻の一覧とタイルを返す。rain・thunder・tornado・nd は {分: 色}。"""

    def __init__(self, loc):
        self.loc = loc
        self.base = B0  # rain
        self.n3base = B0
        self.rain: dict[int, tuple] = {}
        self.thunder: dict[int, tuple] = {}
        self.tornado: dict[int, tuple] = {}
        self.nd: dict[str, tuple] = {}
        self.none_tiles: set[tuple[str, int]] = set()
        self.fail = False
        self.calls: list[str] = []

    async def json(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("down")
        if url == AMEDAS_TABLE_URL:
            return TABLE
        if url == FORECAST_AREA_URL:
            return FA
        if url.endswith("targetTimes_N1.json"):
            return [{"basetime": _ts(self.base - dt.timedelta(minutes=5 * k)),
                     "validtime": _ts(self.base - dt.timedelta(minutes=5 * k)),
                     "elements": ["hrpns", "hrpns_nd"]} for k in range(3)]
        if url.endswith("targetTimes_N2.json"):
            return [{"basetime": _ts(self.base), "validtime": _ts(self.base + dt.timedelta(minutes=5 * k)),
                     "elements": ["hrpns", "hrpns_nd"]} for k in range(12, 0, -1)]
        if url.endswith("targetTimes_N3.json"):
            rows = [{"basetime": _ts(self.n3base + dt.timedelta(minutes=5)),
                     "validtime": _ts(self.n3base + dt.timedelta(minutes=5)), "elements": ["liden"]}]
            rows += [{"basetime": _ts(self.n3base), "validtime": _ts(self.n3base + dt.timedelta(minutes=10 * k)),
                      "elements": ["thns", "thns_nd", "trns", "trns_nd"]} for k in range(6, -1, -1)]
            return rows
        raise OSError(f"unexpected {url}")

    async def tile(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("down")
        m = re.search(r"/nowc/(\d{14})/none/(\d{14})/surf/(\w+)/(\d+)/(\d+)/(\d+)\.png$", url)
        assert m, url
        base, valid, el, z = m.group(1), m.group(2), m.group(3), int(m.group(4))
        x, y, px, py = tile_pixel(*self.loc, z)
        if (int(m.group(5)), int(m.group(6))) != (x, y):
            return _png()
        bt = dt.datetime.strptime(base, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        vt = dt.datetime.strptime(valid, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        off = int((vt - bt).total_seconds() // 60)
        if el.endswith("_nd"):
            c = self.nd.get(el)
            return None if c is None else _png(px, py, c)
        if (el, off) in self.none_tiles:
            return None
        src = {"hrpns": self.rain, "thns": self.thunder, "trns": self.tornado}[el]
        return _png(px, py, src.get(off))

    def tile_calls(self):
        return [u for u in self.calls if u.endswith(".png")]

    def step(self, minutes=5):
        self.base += dt.timedelta(minutes=minutes)
        if (self.base - self.n3base) >= dt.timedelta(minutes=10):
            self.n3base += dt.timedelta(minutes=10)


def _coord(hass, fake, location=None, threshold=1.0):
    c = JmaNowcastCoordinator(hass, None, "440000", "440010", "4420100", "大分市", "auto",
                              location=location, threshold=threshold)
    c._fetch_json = fake.json
    c._fetch_tile = fake.tile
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
