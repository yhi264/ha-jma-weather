"""アメダスのコーディネーター（JmaAmedasCoordinator）の試験。"""
import copy
import datetime as dt
import json
import logging
import pathlib
import re

import aiohttp
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.const import (
    AMEDAS_TABLE_URL, EVENT_AMEDAS, FORECAST_AREA_URL,
)
from custom_components.jma_weather.coordinator import JmaAmedasCoordinator

from nowcast_fake import http_error

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
T0 = dt.datetime(2026, 12, 10, 0, 50, tzinfo=JST)


def _load(name):
    return json.loads((FX / name).read_text())


TABLE = _load("amedastable_min.json")
FA = _load("forecast_area_min.json")
POINTS00 = {c: _load(f"amedas_{c}_00.json") for c in ("83216", "82306", "82182", "85106")}


def _block(t):
    return f"{t:%Y%m%d}_{(t.hour // 3) * 3:02d}"


def _point_at(code, t, p10=None, p1h=None):
    """材料の最新の観測を、時刻 t の 1 件だけの区切りにする（降水を差し替えられる）。"""
    raw = POINTS00[code]
    rec = copy.deepcopy(raw[sorted(raw)[-1]])
    if p10 is not None:
        rec["precipitation10m"] = [p10, 0]
    if p1h is not None:
        rec["precipitation1h"] = [p1h, 0]
    return {t.strftime("%Y%m%d%H%M%S"): rec}


class Fake:
    """URL ごとに返すものを決める。points は {(番号, 区切り): JSON}。無いものは 404 の代わりに例外。"""

    def __init__(self, latest, points):
        self.latest = latest
        self.points = points
        self.calls = []
        self.fail = False

    async def json(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("down")
        if url == AMEDAS_TABLE_URL:
            return TABLE
        if url == FORECAST_AREA_URL:
            return FA
        m = re.search(r"/point/(\d+)/(\d{8}_\d{2})\.json$", url)
        if m and (m.group(1), m.group(2)) in self.points:
            return self.points[(m.group(1), m.group(2))]
        if m:
            raise aiohttp.ClientResponseError(None, (), status=404, message=url)
        raise OSError(f"unexpected {url}")

    async def text(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("down")
        return self.latest.isoformat()

    def point_calls(self):
        return [u for u in self.calls if "/point/" in u]


def _coord(hass, fake, station="auto"):
    c = JmaAmedasCoordinator(hass, None, "440000", "440010", "4420100", "大分市", station)
    c._fetch_json = fake.json
    c._fetch_text = fake.text
    return c


def _all00():
    return {(c, "20261210_00"): POINTS00[c] for c in POINTS00}


async def test_auto_station_and_values(hass):
    c = _coord(hass, Fake(T0, _all00()))
    await c.async_refresh()
    d = c.data
    assert d["station"] == {"code": "83216", "name": "大分"}
    assert d["observed_at"] == T0
    v = d["values"]["temp"]
    assert v["station_code"] == "83216" and v["distance_km"] is None
    assert v["value"] == POINTS00["83216"]["20261210005000"]["temp"][0]
    assert d["times"]["maxTemp"] == T0


async def test_selected_station(hass):
    c = _coord(hass, Fake(T0, _all00()), station="82306")
    await c.async_refresh()
    assert c.data["station"]["code"] == "82306"
    assert c.data["values"]["humidity"]["station_code"] == "82306"


async def test_unknown_station_falls_back_to_auto(hass):
    c = _coord(hass, Fake(T0, _all00()), station="99999")
    await c.async_refresh()
    assert c.data["station"]["code"] == "83216"


async def test_fill_from_neighbor(hass):
    c = _coord(hass, Fake(T0, _all00()), station="82306")
    await c.async_refresh()
    v = c.data["values"]["normalPressure"]
    assert v["station_code"] == "82182" and v["station_name"] == "福岡"
    assert 30 < v["distance_km"] < 45


async def test_unknown_when_no_source(hass):
    pts = _all00()
    del pts[("82182", "20261210_00")]
    c = _coord(hass, Fake(T0, pts), station="82306")
    await c.async_refresh()
    assert "normalPressure" not in c.data["values"]
    assert c.data["values"]["temp"]["station_code"] == "82306"


async def test_previous_block_on_404(hass):
    t = dt.datetime(2026, 12, 10, 3, 0, tzinfo=JST)  # 03 の区切りがまだ無い
    c = _coord(hass, Fake(t, _all00()))
    await c.async_refresh()
    assert c.last_update_success
    assert c.data["values"]["temp"]["station_code"] == "83216"
    assert c.data["observed_at"] == T0


async def test_failure_when_no_observation(hass):
    c = _coord(hass, Fake(T0, {}))
    await c.async_refresh()
    assert not c.last_update_success


async def test_skip_when_caught_up(hass):
    fake = Fake(T0, _all00())
    c = _coord(hass, fake)
    await c.async_refresh()
    n = len(fake.point_calls())
    await c.async_refresh()
    assert len(fake.point_calls()) == n
    assert c.last_update_success


async def test_refetch_when_behind(hass):
    pts = _all00()
    t_old = dt.datetime(2026, 12, 10, 0, 40, tzinfo=JST)
    pts[("83216", "20261210_00")] = _point_at("83216", t_old)
    fake = Fake(T0, pts)
    c = _coord(hass, fake)
    await c.async_refresh()
    n = len(fake.point_calls())
    pts[("83216", "20261210_00")] = _point_at("83216", T0)
    await c.async_refresh()
    assert len(fake.point_calls()) > n
    assert c.data["observed_at"] == T0


def _rain_round(fake, t, p10, p1h):
    fake.latest = t
    fake.points = {("83216", _block(t)): _point_at("83216", t, p10, p1h)}


async def test_no_event_first_and_after_failure(hass):
    events = async_capture_events(hass, EVENT_AMEDAS)
    fake = Fake(T0, {})
    c = _coord(hass, fake)
    t = T0
    _rain_round(fake, t, 0.5, 0.5)
    await c.async_refresh()
    assert c.data["raining"] is True and events == []
    fake.fail = True
    await c.async_refresh()
    assert not c.last_update_success
    fake.fail = False
    t += dt.timedelta(minutes=10)
    _rain_round(fake, t, 0.0, 0.0)
    await c.async_refresh()
    assert c.data["raining"] is False and events == []
    t += dt.timedelta(minutes=10)
    _rain_round(fake, t, 0.5, 0.5)
    await c.async_refresh()
    await hass.async_block_till_done()
    assert c.data["raining"] is True
    assert [e.data["kind"] for e in events] == ["rain_start"]
    ev = events[0].data
    assert ev["class20_code"] == "4420100" and ev["area_name"] == "大分市"
    assert ev["station_code"] == "83216" and ev["station_name"] == "大分"
    assert ev["observed_at"] == t.isoformat()
    assert ev["precipitation10m"] == 0.5 and ev["precipitation1h"] == 0.5


async def test_rain_stop_event(hass):
    events = async_capture_events(hass, EVENT_AMEDAS)
    fake = Fake(T0, {})
    c = _coord(hass, fake)
    t = T0
    for p10, p1h in ((0.5, 0.5), (0.0, 0.5), (0.0, 0.0)):
        _rain_round(fake, t, p10, p1h)
        await c.async_refresh()
        t += dt.timedelta(minutes=10)
    await hass.async_block_till_done()
    assert [e.data["kind"] for e in events] == ["rain_stop"]
    assert c.data["rain_station"] == {"code": "83216", "name": "大分"}


async def test_same_observation_no_rain_judgement(hass):
    events = async_capture_events(hass, EVENT_AMEDAS)
    fake = Fake(T0, {})
    c = _coord(hass, fake)
    _rain_round(fake, T0, 0.0, 0.0)
    await c.async_refresh()
    # latest_time は進んだが、観測所の観測はまだ古いまま
    fake.latest = T0 + dt.timedelta(minutes=10)
    fake.points[("83216", "20261210_00")] = _point_at("83216", T0, 0.5, 0.5)
    await c.async_refresh()
    await hass.async_block_till_done()
    assert events == [] and c.data["raining"] is False


async def test_amedas_failure_keeps_entry_loaded(hass, setup_forecast_entry):
    entry = await setup_forecast_entry(dt.datetime(2026, 12, 9, 18, 0, tzinfo=JST))
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.amedas.last_update_success is False
    assert hass.states.get("sensor.jma_weather_1310100_warnings") is not None


async def test_main_station_error_is_failure_not_switch(hass):
    """選んだ観測所の取得の失敗（404 以外）は、近くの観測所に切り替えず失敗にする。"""
    events = async_capture_events(hass, EVENT_AMEDAS)
    pts = _all00()
    fake = Fake(T0, pts)
    c = _coord(hass, fake, station="82306")
    pts[("82306", "20261210_00")] = _point_at("82306", T0, 0.5, 0.5)
    await c.async_refresh()
    assert c.data["raining"] is True
    orig = fake.json

    async def timeout_main(url):
        if "/point/82306/" in url:
            raise TimeoutError("slow")
        return await orig(url)

    c._fetch_json = timeout_main
    fake.latest = T0 + dt.timedelta(minutes=10)
    await c.async_refresh()
    assert not c.last_update_success
    await hass.async_block_till_done()
    assert events == []


async def test_rain_source_change_no_event(hass):
    """降水の出どころの観測所が替わったときは、その回は判定だけしてイベントを流さない。"""
    events = async_capture_events(hass, EVENT_AMEDAS)
    fake = Fake(T0, {})
    c = _coord(hass, fake)
    _rain_round(fake, T0, 0.5, 0.5)
    await c.async_refresh()
    # 大分の区切りに降水が無くなり（キーごと欠け）、近くの観測所の 0.0 が使われる
    t = T0 + dt.timedelta(minutes=10)
    rec = _point_at("83216", t)
    k = next(iter(rec))
    for key in ("precipitation10m", "precipitation1h", "precipitation3h", "precipitation24h"):
        rec[k].pop(key)
    fake.latest = t
    fake.points = {("83216", _block(t)): rec, ("83341", _block(t)): {k: {"precipitation10m": [0.0, 0], "precipitation1h": [0.0, 0]}}}
    await c.async_refresh()
    await hass.async_block_till_done()
    assert c.data["rain_station"]["code"] != "83216"
    assert events == []


async def test_point_http_error_log_has_no_station(hass, caplog):
    """観測所の点の取得が 403 でも、ログ（DEBUG・例外の連鎖を含む）に観測所の URL が出ない。"""
    fake = Fake(T0, _all00())
    c = _coord(hass, fake, station="82306")

    async def forbidden(url):
        if "/point/" in url:
            raise http_error(url, 403)
        return await Fake.json(fake, url)

    c._fetch_json = forbidden
    with caplog.at_level(logging.DEBUG):
        await c.async_refresh()
    assert not c.last_update_success
    assert "/point/" not in caplog.text
    assert "82306" not in caplog.text
    assert "HTTP 403" in caplog.text
    assert "/point/" not in str(c.last_exception)
    assert c.last_exception.__cause__ is None
