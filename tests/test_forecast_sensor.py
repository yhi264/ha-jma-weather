"""予報のセンサーの試験。"""
import datetime as dt
from unittest.mock import patch

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import async_fire_time_changed

JST = dt.timezone(dt.timedelta(hours=9))
P = "sensor.jma_weather_1310100_fc_"
ENABLED = {"weather_today", "weather_tomorrow", "pop_today_max", "pop_tomorrow_max", "pop_now",
           "temp_max_today", "temp_max_tomorrow", "temp_min_tomorrow"}


async def test_enabled_default_set(hass, setup_forecast_entry):
    entry = await setup_forecast_entry(dt.datetime(2026, 12, 10, 8, 0, tzinfo=JST))
    reg = er.async_get(hass)
    ents = er.async_entries_for_config_entry(reg, entry.entry_id)
    fc = [e for e in ents if "_fc_" in e.unique_id or e.unique_id == f"{entry.entry_id}_weather"]
    enabled = {e.unique_id.split("_fc_")[-1] for e in fc if e.disabled_by is None}
    assert enabled == ENABLED | {f"{entry.entry_id}_weather"}
    assert len(fc) == 9 + 27
    assert reg.async_get(P + "week_d3_weather").disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert reg.async_get(P + "overview").disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_today_uses_jst_date_not_report_order(hass, setup_forecast_entry):
    # 材料は 12-09 17 時の報。12-10 の 3 時には「今日」は 12-10
    await setup_forecast_entry(dt.datetime(2026, 12, 10, 3, 0, tzinfo=JST))
    st = hass.states.get(P + "weather_today")
    assert st.state == "雨　時々　くもり"
    assert st.attributes["weather_code"] == "302"
    assert st.attributes["condition"] == "rainy"
    assert hass.states.get(P + "weather_tomorrow").state == "くもり　一時　雨"
    assert hass.states.get(P + "temp_max_today").state == "10.0"
    assert hass.states.get(P + "temp_min_tomorrow").state == "7.0"


async def test_missing_day_unknown(hass, setup_forecast_entry):
    await setup_forecast_entry(dt.datetime(2026, 12, 20, 8, 0, tzinfo=JST))
    assert hass.states.get(P + "weather_today").state == "unknown"
    assert hass.states.get(P + "pop_today_max").state == "unknown"


async def test_pop_now(hass, setup_forecast_entry):
    await setup_forecast_entry(dt.datetime(2026, 12, 10, 7, 0, tzinfo=JST))
    st = hass.states.get(P + "pop_now")
    assert st.state == "50"
    assert len(st.attributes["slots"]) == 5
    assert hass.states.get(P + "pop_today_max").state == "60"
    assert hass.states.get(P + "pop_tomorrow_max").state == "50"


async def test_today_rolls_at_jst_midnight(hass, setup_forecast_entry, freezer):
    freezer.move_to(dt.datetime(2026, 12, 9, 14, 59, 30, tzinfo=dt.timezone.utc))
    entry = await setup_forecast_entry(dt.datetime(2026, 12, 9, 23, 59, 30, tzinfo=JST))
    assert hass.states.get(P + "weather_today").state != "雨　時々　くもり"
    calls = []
    orig = type(entry.runtime_data.forecast)._fetch_json

    async def spy(self, url):
        calls.append(url)
        return await orig(self, url)

    new_now = dt.datetime(2026, 12, 10, 0, 0, 1, tzinfo=JST)
    with patch("custom_components.jma_weather.coordinator.JmaForecastCoordinator._now",
               lambda self: new_now), \
         patch("custom_components.jma_weather.coordinator.JmaForecastCoordinator._fetch_json", spy):
        fire = dt.datetime(2026, 12, 9, 15, 0, 1, tzinfo=dt.timezone.utc)
        freezer.move_to(fire)
        async_fire_time_changed(hass, fire)
        await hass.async_block_till_done()
    assert hass.states.get(P + "weather_today").state == "雨　時々　くもり"
    assert calls == []
