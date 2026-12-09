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
