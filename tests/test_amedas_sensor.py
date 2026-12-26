"""アメダスのセンサーと雨の binary_sensor の試験。"""
import copy
import datetime as dt

from homeassistant.helpers import entity_registry as er

JST = dt.timezone(dt.timedelta(hours=9))
P = "sensor.jma_weather_4420100_am_"
RAIN = "binary_sensor.jma_weather_4420100_am_rain"
ENABLED = {"temp", "humidity", "precip_10m", "precip_1h", "wind_speed",
           "temp_max_today", "temp_min_today"}
ALL = ENABLED | {"precip_3h", "precip_24h", "wind_direction", "gust", "sun_10m", "sun_1h",
                 "pressure", "visibility", "snow_depth", "weather", "observed_at"}


async def _enable(hass, entry, keys):
    reg = er.async_get(hass)
    for k in keys:
        reg.async_update_entity(P + k, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def test_enabled_by_default(hass, setup_amedas_entry):
    entry, _ = await setup_amedas_entry()
    reg = er.async_get(hass)
    ents = er.async_entries_for_config_entry(reg, entry.entry_id)
    am = {e.unique_id.split("_am_")[-1]: e for e in ents if "_am_" in e.unique_id}
    assert set(am) == ALL | {"rain"}
    assert {k for k, e in am.items() if e.disabled_by is None} == ENABLED | {"rain"}
    assert reg.async_get(P + "pressure").disabled_by is er.RegistryEntryDisabler.INTEGRATION
    for k in ENABLED:
        assert hass.states.get(P + k) is not None


async def test_temp_value_and_attrs(hass, setup_amedas_entry):
    entry, ctrl = await setup_amedas_entry()
    rec = ctrl["points"][("83216", "20261210_00")]["20261210005000"]
    st = hass.states.get(P + "temp")
    assert float(st.state) == rec["temp"][0]
    assert st.attributes["unit_of_measurement"] == "°C"
    assert st.attributes["station_code"] == "83216"
    assert st.attributes["station_name"] == "大分"
    assert st.attributes["observed_at"] == "2026-12-10T00:50:00+09:00"
    assert "distance_km" not in st.attributes
    mx = hass.states.get(P + "temp_max_today")
    assert float(mx.state) == rec["maxTemp"][0]
    assert mx.attributes["time"] == "2026-12-10T00:50:00+09:00"


async def test_filled_attrs(hass, setup_amedas_entry):
    entry, _ = await setup_amedas_entry(options={"amedas_station": "82306"})
    await _enable(hass, entry, ["pressure"])
    st = hass.states.get(P + "pressure")
    assert st.attributes["station_code"] == "82182"
    assert 30 < st.attributes["distance_km"] < 45
    assert "station_pressure" in st.attributes


async def test_unknown_without_source(hass, setup_amedas_entry):
    entry, ctrl = await setup_amedas_entry(options={"amedas_station": "82306"})
    del ctrl["points"][("82182", "20261210_00")]
    await _enable(hass, entry, ["pressure", "visibility"])
    assert hass.states.get(P + "pressure").state == "unknown"


async def test_rain_binary_sensor(hass, setup_amedas_entry):
    entry, ctrl = await setup_amedas_entry()
    assert hass.states.get(RAIN).state == "off"
    t = ctrl["latest"] + dt.timedelta(minutes=10)
    raw = ctrl["points"][("83216", "20261210_00")]
    rec = copy.deepcopy(raw["20261210005000"])
    rec["precipitation10m"] = [0.5, 0]
    rec["precipitation1h"] = [0.5, 0]
    ctrl["points"][("83216", "20261210_00")] = {**raw, "20261210010000": rec}
    ctrl["latest"] = t
    await entry.runtime_data.amedas.async_refresh()
    await hass.async_block_till_done()
    st = hass.states.get(RAIN)
    assert st.state == "on"
    assert st.attributes["station_code"] == "83216"
    assert st.attributes["precipitation10m"] == 0.5


async def test_wind_direction_text(hass, setup_amedas_entry):
    entry, ctrl = await setup_amedas_entry()
    await _enable(hass, entry, ["wind_direction", "gust", "observed_at"])
    rec = ctrl["points"][("83216", "20261210_00")]["20261210005000"]
    st = hass.states.get(P + "wind_direction")
    assert st.state in {"静穏", "北北東", "北東", "東北東", "東", "東南東", "南東", "南南東", "南",
                        "南南西", "南西", "西南西", "西", "西北西", "北西", "北北西", "北"}
    assert st.attributes["degrees"] == (None if rec["windDirection"][0] == 0
                                        else rec["windDirection"][0] * 22.5 % 360)
    assert hass.states.get(P + "wind_speed").attributes["unit_of_measurement"] == "m/s"
    g = hass.states.get(P + "gust")
    assert float(g.state) == rec["gust"][0]
    assert g.attributes["direction"] == "北北西"  # gustDirection 15
    assert g.attributes["time"] == "2026-12-10T00:07:00+09:00"  # {15, 7} UTC
    assert hass.states.get(P + "observed_at").state == "2026-12-09T15:50:00+00:00"


async def test_observed_weather(hass, setup_amedas_entry):
    entry, ctrl = await setup_amedas_entry()
    raw = ctrl["points"][("83216", "20261210_00")]
    for k in raw:
        raw[k].pop("weather", None)
    raw["20261210000000"]["weather"] = [9, 0]
    await _enable(hass, entry, ["weather"])
    st = hass.states.get(P + "weather")
    assert st.state == "みぞれ"
    assert st.attributes["code"] == 9
    assert st.attributes["station_name"] == "大分"
    # the hourly observation's own time, not the latest 10-minute one
    assert st.attributes["observed_at"] == "2026-12-10T00:00:00+09:00"


async def test_observed_weather_unknown_at_unmanned_station(hass, setup_amedas_entry):
    entry, _ = await setup_amedas_entry(options={"amedas_station": "82306"})
    await _enable(hass, entry, ["weather"])
    assert hass.states.get(P + "weather").state == "unknown"


async def test_unavailable_when_amedas_fails(hass, setup_forecast_entry):
    await setup_forecast_entry(dt.datetime(2026, 12, 9, 18, 0, tzinfo=JST))
    assert hass.states.get("sensor.jma_weather_1310100_am_temp").state == "unavailable"
    assert hass.states.get("binary_sensor.jma_weather_1310100_am_rain").state == "unavailable"
