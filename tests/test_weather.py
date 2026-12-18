"""weather エンティティの試験。"""
import datetime as dt

JST = dt.timezone(dt.timedelta(hours=9))
WID = "weather.jma_weather_1310100"


async def test_weather_state_and_forecast(hass, setup_forecast_entry):
    await setup_forecast_entry(dt.datetime(2026, 12, 10, 8, 0, tzinfo=JST))
    st = hass.states.get(WID)
    assert st is not None
    assert st.state == "rainy"  # 12-10 は 302 雨時々くもり
    resp = await hass.services.async_call(
        "weather", "get_forecasts", {"entity_id": WID, "type": "daily"},
        blocking=True, return_response=True,
    )
    daily = resp[WID]["forecast"]
    assert daily[0]["datetime"].startswith("2026-12-10")
    assert len(daily) <= 7
    assert daily[0]["temperature"] == 10.0
    assert daily[0]["templow"] == 8.0
    assert daily[0]["precipitation_probability"] == 60


async def test_weather_attributes(hass, setup_forecast_entry):
    await setup_forecast_entry(dt.datetime(2026, 12, 10, 8, 0, tzinfo=JST))
    a = hass.states.get(WID).attributes
    assert a["wind"] == "北の風"
    assert a["wave"] == "０．５メートル"
    assert a["weather_text"] == "雨　時々　くもり"
    assert "overview_headline" in a and a["overview_text"].startswith("　前線が")
    assert a["report_datetime"] == "2026-12-09T17:00:00+09:00"
    assert a["area_name"] == "千代田区"


OITA = "weather.jma_weather_4420100"


async def test_weather_current_from_amedas(hass, setup_amedas_entry):
    _, ctrl = await setup_amedas_entry()
    rec = ctrl["points"][("83216", "20261210_00")]["20261210005000"]
    a = hass.states.get(OITA).attributes
    assert a["temperature"] == rec["temp"][0]
    assert a["humidity"] == rec["humidity"][0]
    # weather エンティティの風速は HA の単位系に従う（試験の環境は km/h）
    assert a["wind_speed"] == round(rec["wind"][0] * 3.6, 2) and a["wind_speed_unit"] == "km/h"
    assert a["wind_bearing"] == rec["windDirection"][0] * 22.5 % 360
    assert a["pressure"] == rec["normalPressure"][0] and a["pressure_unit"] == "hPa"
    assert a["observed_at"] == "2026-12-10T00:50:00+09:00"
    assert a["amedas_station"] == "大分"


async def test_weather_current_none_when_stale(hass, setup_amedas_entry):
    await setup_amedas_entry(now=dt.datetime(2026, 12, 10, 2, 51, tzinfo=JST))
    a = hass.states.get(OITA).attributes
    assert "temperature" not in a and "humidity" not in a
    assert hass.states.get(OITA).state not in ("unknown", "unavailable")


async def test_weather_forecast_without_amedas(hass, setup_forecast_entry):
    await setup_forecast_entry(dt.datetime(2026, 12, 10, 8, 0, tzinfo=JST))
    st = hass.states.get(WID)
    assert st.state == "rainy"
    assert "temperature" not in st.attributes


async def test_weather_today_blends_amedas(hass, setup_amedas_entry):
    """今日の欄の最高・最低は、予報とアメダスの今日の実測から決める（0:50 は最低が低い方、最高が高い方）。"""
    entry, ctrl = await setup_amedas_entry()
    rec = ctrl["points"][("83216", "20261210_00")]["20261210005000"]
    fc_day = next(d for d in entry.runtime_data.forecast.data["forecast"]["days"] if d["date"] == "2026-12-10")
    resp = await hass.services.async_call(
        "weather", "get_forecasts", {"entity_id": OITA, "type": "daily"},
        blocking=True, return_response=True,
    )
    today = resp[OITA]["forecast"][0]
    assert today["datetime"].startswith("2026-12-10")
    obs_max, obs_min = rec["maxTemp"][0], rec["minTemp"][0]
    exp_min = obs_min if fc_day["temp_min"] is None else min(obs_min, fc_day["temp_min"])
    exp_max = obs_max if fc_day["temp_max"] is None else max(obs_max, fc_day["temp_max"])
    assert today["templow"] == exp_min
    assert today["temperature"] == exp_max
    a = hass.states.get(OITA).attributes
    assert a["today_temp_min_source"] == ("observed" if exp_min == obs_min else "forecast")
    assert a["today_temp_max_source"] == ("observed" if exp_max == obs_max else "forecast")
    # tomorrow stays the forecast
    tmr = next(d for d in entry.runtime_data.forecast.data["forecast"]["days"] if d["date"] == "2026-12-11")
    assert resp[OITA]["forecast"][1]["temperature"] == tmr["temp_max"]


async def test_weather_today_ignores_midnight_observation(hass, setup_amedas_entry):
    """0:00 の観測（前日の最高・最低）は使わず、予報を出す。"""
    entry, ctrl = await setup_amedas_entry(now=dt.datetime(2026, 12, 10, 0, 5, tzinfo=JST))
    fc_day = next(d for d in entry.runtime_data.forecast.data["forecast"]["days"] if d["date"] == "2026-12-10")
    entry.runtime_data.amedas.data["values"]["maxTemp"]["observed_at"] = dt.datetime(2026, 12, 9, 23, 50, tzinfo=JST)
    entry.runtime_data.amedas.data["values"]["minTemp"]["observed_at"] = dt.datetime(2026, 12, 9, 23, 50, tzinfo=JST)
    resp = await hass.services.async_call(
        "weather", "get_forecasts", {"entity_id": OITA, "type": "daily"},
        blocking=True, return_response=True,
    )
    today = resp[OITA]["forecast"][0]
    assert today.get("temperature") == fc_day["temp_max"]
    assert today.get("templow") == fc_day["temp_min"]
