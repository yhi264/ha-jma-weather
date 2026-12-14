"""キキクルのセンサーと警戒以上の binary_sensor の試験。"""
import datetime as dt

JST = dt.timezone(dt.timedelta(hours=9))

P = "sensor.jma_weather_4420100_ks_"
A = "binary_sensor.jma_weather_4420100_ks_alert"


async def _refresh(hass, entry, kfake, **kw):
    for k, v in kw.items():
        setattr(kfake, k, v)
    kfake.base = kfake.base + dt.timedelta(minutes=10)
    await entry.runtime_data.kikikuru.async_refresh()
    await hass.async_block_till_done()


def _line(north_km):
    from kikikuru_fake import OITA, offset
    return [offset(*OITA, north_km, -0.3), offset(*OITA, north_km, 0.3)]


async def test_sensors_values_and_attrs(hass, setup_kikikuru_entry):
    entry, kfake = await setup_kikikuru_entry()
    for key in ("land", "inund", "flood", "river"):
        assert hass.states.get(P + key).state == "0", key
    await _refresh(hass, entry, kfake, land=(170, 0, 170), flood=[(2, _line(1.0))],
                   river=[({"level": 4, "fcstAreaNameJP": "A川下流"}, _line(1.0))])
    land = hass.states.get(P + "land")
    assert land.state == "3"
    assert land.attributes["label"] == "危険" and land.attributes["alert_level"] == 4
    assert land.attributes["basetime"] == kfake.base.astimezone(JST).isoformat()
    assert land.attributes["location_source"] == "option"
    assert "radius_km" not in land.attributes
    flood = hass.states.get(P + "flood")
    assert flood.state == "2" and flood.attributes["radius_km"] == 2.0
    river = hass.states.get(P + "river")
    assert river.state == "4" and river.attributes["label"] == "氾濫危険"
    assert river.attributes["alert_level"] == 4 and river.attributes["areas"] == ["A川下流"]
    inund = hass.states.get(P + "inund")
    assert inund.attributes["label"] == "なし" and inund.attributes.get("alert_level") is None


async def test_alert_on(hass, setup_kikikuru_entry):
    entry, kfake = await setup_kikikuru_entry()
    assert hass.states.get(A).state == "off"
    await _refresh(hass, entry, kfake, inund=(255, 40, 0))
    st = hass.states.get(A)
    assert st.state == "on" and st.attributes["elements"] == ["inund"]
    await _refresh(hass, entry, kfake, inund=None,
                   river=[({"level": 2, "fcstAreaNameJP": "A川"}, _line(1.0))])
    assert hass.states.get(A).state == "off"  # river 2 (氾濫注意) is below 警戒
    await _refresh(hass, entry, kfake, river=[({"level": 3, "fcstAreaNameJP": "A川"}, _line(1.0))])
    assert hass.states.get(A).state == "on"


async def test_alert_unknown_not_off(hass, setup_kikikuru_entry):
    entry, kfake = await setup_kikikuru_entry()
    await _refresh(hass, entry, kfake, land=(0, 255, 0))
    assert hass.states.get(P + "land").state == "unknown"
    assert hass.states.get(A).state == "unknown"


async def test_alert_on_despite_unknown(hass, setup_kikikuru_entry):
    entry, kfake = await setup_kikikuru_entry()
    await _refresh(hass, entry, kfake, land=(0, 255, 0), flood=[(2, _line(0.5))])
    assert hass.states.get(A).state == "on"
    assert hass.states.get(A).attributes["elements"] == ["flood"]


async def test_no_coordinates_in_attrs(hass, setup_kikikuru_entry):
    await setup_kikikuru_entry()
    for eid in [P + k for k in ("land", "inund", "flood", "river")] + [A]:
        attrs = hass.states.get(eid).attributes
        assert not {"latitude", "longitude", "lat", "lon"} & set(attrs), eid


async def test_river_level_one_label(hass, setup_kikikuru_entry):
    """Level 1 of a designated river section is below 氾濫注意: no raw number, no alert level."""
    entry, kfake = await setup_kikikuru_entry()
    await _refresh(hass, entry, kfake, river=[({"level": 1, "fcstAreaNameJP": "B川"}, _line(1.0))])
    river = hass.states.get(P + "river")
    assert river.state == "1"
    assert river.attributes["label"] == "氾濫注意未満"
    assert river.attributes.get("alert_level") is None
