"""ナウキャストのセンサーと 1 時間以内の雨の binary_sensor の試験。"""
import datetime as dt

from homeassistant.helpers import entity_registry as er

JST = dt.timezone(dt.timedelta(hours=9))

P = "sensor.jma_weather_4420100_nc_"
B = "binary_sensor.jma_weather_4420100_nc_rain_1h"
ENABLED = ("rain_now", "rain_max_1h", "rain_start_in", "thunder_now", "thunder_max_1h",
           "tornado_max_1h")


async def test_enabled_by_default(hass, setup_nowcast_entry):
    entry, _ = await setup_nowcast_entry()
    for key in ENABLED:
        assert hass.states.get(P + key) is not None, key
    assert hass.states.get(B) is not None
    reg = er.async_get(hass)
    ent = reg.async_get(P + "tornado_now")
    assert ent is not None and ent.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(P + "tornado_now") is None


async def test_rain_values_and_attrs(hass, setup_nowcast_entry):
    entry, fake = await setup_nowcast_entry()
    fake.rain = {20: (160, 210, 255)}
    fake.step()
    await entry.runtime_data.nowcast.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(P + "rain_now").state) == 0.0
    st = hass.states.get(P + "rain_max_1h")
    assert float(st.state) == 1.0
    assert st.attributes["range"] == "1–5"
    assert st.attributes["at"] is not None
    assert "latitude" not in st.attributes and "longitude" not in st.attributes
    assert st.attributes["location_source"] == "option"
    assert st.attributes["basetime"] == fake.base.astimezone(JST).isoformat()
    assert hass.states.get(P + "rain_start_in").state == "20"


async def test_rain_binary_sensor(hass, setup_nowcast_entry):
    entry, fake = await setup_nowcast_entry()
    assert hass.states.get(B).state == "off"
    fake.rain = {30: (33, 140, 255)}
    fake.step()
    await entry.runtime_data.nowcast.async_refresh()
    await hass.async_block_till_done()
    st = hass.states.get(B)
    assert st.state == "on"
    assert st.attributes["start_in"] == 30


async def test_thunder_values(hass, setup_nowcast_entry):
    entry, fake = await setup_nowcast_entry()
    fake.thunder = {20: (255, 170, 0)}
    fake.step(10)
    await entry.runtime_data.nowcast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(P + "thunder_now").state == "0"
    assert hass.states.get(P + "thunder_max_1h").state == "2"
    assert hass.states.get(P + "tornado_max_1h").state == "0"


async def test_missing_is_unknown(hass, setup_nowcast_entry):
    entry, fake = await setup_nowcast_entry()
    fake.nd = {"hrpns_nd": (128, 128, 128)}
    fake.step()
    await entry.runtime_data.nowcast.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(P + "rain_now").state == "unknown"
    assert hass.states.get(P + "rain_start_in").state == "unknown"
    assert hass.states.get(B).state == "unknown"
