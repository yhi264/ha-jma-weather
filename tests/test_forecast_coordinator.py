"""JmaForecastCoordinator の試験（材料は 2026-12-09 17 時の実物）。"""
import copy
import datetime as dt
import json
import pathlib
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant.common import MockConfigEntry, async_capture_events

from custom_components.jma_weather.const import (
    CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_OFFICE, DOMAIN,
)
from custom_components.jma_weather.coordinator import JmaForecastCoordinator

FX = pathlib.Path(__file__).parent / "fixtures"
FA = json.loads((FX / "forecast_area_min.json").read_text())
WA = json.loads((FX / "week_area_min.json").read_text())
F130 = json.loads((FX / "forecast_130000.json").read_text())
OV = json.loads((FX / "overview_130000.json").read_text())
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 9, 18, 0, tzinfo=JST)
EV = "jma_weather_forecast"


def make(hass):
    c = JmaForecastCoordinator(hass, session=None, office_code="130000", class10_code="130010",
                               class20_code="1310100", area_name="千代田区")
    c._now = lambda: NOW
    return c


async def run(coord, fc=F130, ov=OV, calls=None):
    async def fetch(url):
        if calls is not None:
            calls.append(url)
        if url.endswith("forecast_area.json"):
            return FA
        if url.endswith("week_area.json"):
            return WA
        if "overview_forecast" in url:
            return ov
        return fc

    with patch.object(coord, "_fetch_json", side_effect=fetch):
        data = await coord._async_update_data()
        coord.async_set_updated_data(data)
        return data


def newer(fc, rdt="2026-12-10T05:00:00+09:00", code10=None):
    f = copy.deepcopy(fc)
    f[0]["reportDatetime"] = rdt
    if code10 is not None:
        area = f[0]["timeSeries"][0]["areas"][0]
        area["weatherCodes"][1] = code10
        area["weathers"][1] = "晴れ"
    return f


async def test_first_fetch_silent(hass):
    events = async_capture_events(hass, EV)
    data = await run(make(hass))
    await hass.async_block_till_done()
    assert events == []
    assert data["forecast"]["days"]
    assert data["overview"]["report_datetime"] == "2026-12-09T16:39:00+09:00"


async def test_new_report_fires_with_changes(hass):
    events = async_capture_events(hass, EV)
    c = make(hass)
    await run(c)
    await run(c, fc=newer(F130, code10="100"))
    await hass.async_block_till_done()
    assert len(events) == 1
    e = events[0].data
    assert e["kind"] == "forecast"
    assert e["class10_code"] == "130010" and e["class20_code"] == "1310100"
    assert e["area_name"] == "千代田区"
    assert e["report_datetime"] == "2026-12-10T05:00:00+09:00"
    assert e["days"] and "pop_slots" in e
    assert {"date": "2026-12-10", "field": "condition", "before": "rainy", "after": "sunny"} in e["changes"]


async def test_same_report_silent(hass):
    events = async_capture_events(hass, EV)
    c = make(hass)
    await run(c)
    await run(c)
    await hass.async_block_till_done()
    assert events == []


async def test_stale_report_silent(hass):
    events = async_capture_events(hass, EV)
    c = make(hass)
    await run(c, fc=newer(F130))
    data = await run(c, fc=F130)
    await hass.async_block_till_done()
    assert events == []
    assert data["forecast"]["report_datetime"] == "2026-12-10T05:00:00+09:00"


async def test_overview_new_fires(hass):
    events = async_capture_events(hass, EV)
    c = make(hass)
    await run(c)
    await run(c, ov={**OV, "reportDatetime": "2026-12-10T04:40:00+09:00", "headlineText": "見出し"})
    await hass.async_block_till_done()
    assert len(events) == 1
    e = events[0].data
    assert e["kind"] == "overview" and e["headline"] == "見出し" and e["text"].startswith("　前線が")


async def test_area_tables_fetched_once(hass):
    calls = []
    c = make(hass)
    await run(c, calls=calls)
    await run(c, calls=calls)
    assert sum(u.endswith("forecast_area.json") for u in calls) == 1
    assert sum(u.endswith("week_area.json") for u in calls) == 1


async def test_fetch_error_is_update_failed(hass):
    c = make(hass)

    async def boom(url):
        raise OSError("down")

    with patch.object(c, "_fetch_json", side_effect=boom):
        try:
            await c._async_update_data()
        except UpdateFailed:
            pass
        else:
            raise AssertionError("UpdateFailed expected")


async def test_forecast_failure_still_loads_entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, title="JMA 久留米市", unique_id="4020300",
        data={CONF_OFFICE: "400000", CONF_CLASS20: "4020300",
              CONF_CLASS10: "400040", CONF_AREA_NAME: "久留米市"},
    )
    entry.add_to_hass(hass)
    warn = {"4020300": {"warnings": [], "count": 0, "summary": "なし", "has_special_warning": False,
                        "max_level": None, "report_datetime": "", "area_found": True}}
    M = "custom_components.jma_weather.coordinator."
    with patch(M + "JmaWarningCoordinator._async_update_data", return_value=warn), \
         patch(M + "JmaBosaiFeedCoordinator._async_update_data", side_effect=UpdateFailed("x")), \
         patch(M + "JmaForecastCoordinator._async_update_data", side_effect=UpdateFailed("down")):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        assert entry.runtime_data.forecast is not None
        assert hass.states.get("sensor.jma_weather_4020300_warnings") is not None


async def test_overview_failure_keeps_forecast(hass):
    c = make(hass)
    await run(c)

    async def fetch(url):
        if "overview_forecast" in url:
            raise OSError("404")
        return await_fc(url)

    def await_fc(url):
        if url.endswith("forecast_area.json"):
            return FA
        if url.endswith("week_area.json"):
            return WA
        return newer(F130)

    with patch.object(c, "_fetch_json", side_effect=fetch):
        data = await c._async_update_data()
    assert data["forecast"]["report_datetime"] == "2026-12-10T05:00:00+09:00"
    assert data["overview"]["report_datetime"] == "2026-12-09T16:39:00+09:00"  # 前回のまま


async def test_alias_office_url(hass):
    calls = []
    c = JmaForecastCoordinator(hass, session=None, office_code="460040", class10_code="460040",
                               class20_code="4622200", area_name="")
    c._now = lambda: NOW
    fa = {"460040": [{"class10": "460040", "amedas": ["88837"], "class20": "4622200"}]}
    wa = {"460040": [{"srf": "460040", "week": "460040", "amedas": "88837"}]}

    async def fetch(url):
        calls.append(url)
        if url.endswith("forecast_area.json"):
            return fa
        if url.endswith("week_area.json"):
            return wa
        return OV if "overview_forecast" in url else F130

    with patch.object(c, "_fetch_json", side_effect=fetch):
        await c._async_update_data()
    assert any(u.endswith("/forecast/460100.json") for u in calls)
    assert any(u.endswith("/overview_forecast/460100.json") for u in calls)


async def test_overview_first_failure_then_success_silent(hass):
    events = async_capture_events(hass, EV)
    c = make(hass)

    async def fetch_fail_ov(url):
        if "overview_forecast" in url:
            raise OSError("down")
        if url.endswith("forecast_area.json"):
            return FA
        if url.endswith("week_area.json"):
            return WA
        return F130

    with patch.object(c, "_fetch_json", side_effect=fetch_fail_ov):
        await c._async_update_data()
    await run(c)  # 概況が初めて取れた回は「最初の取得」なので流さない
    await hass.async_block_till_done()
    assert events == []


async def test_no_false_temp_max_change_at_17(hass):
    # 11 時の報 -> 17 時の報（今日の最高気温が落ちる）。偽の temp_max 変化を流さない
    events = async_capture_events(hass, EV)
    c = make(hass)
    c._now = lambda: dt.datetime(2026, 12, 9, 17, 30, tzinfo=JST)
    f11 = copy.deepcopy(F130)
    f11[0]["reportDatetime"] = "2026-12-09T11:00:00+09:00"
    ts2 = f11[0]["timeSeries"][2]
    ts2["timeDefines"] = ["2026-12-09T09:00:00+09:00"] + ts2["timeDefines"]
    for a in ts2["areas"]:
        a["temps"] = ["12.0"] + a["temps"]
    first = await run(c, fc=f11)
    assert first["forecast"]["days"][0]["temp_max"] == 12.0
    data = await run(c)
    await hass.async_block_till_done()
    assert len(events) == 1
    assert not [x for x in events[0].data["changes"]
                if x["date"] == "2026-12-09" and x["field"] == "temp_max"]
    assert data["forecast"]["days"][0]["temp_max"] == 12.0
