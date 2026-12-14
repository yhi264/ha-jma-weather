"""台風・火山のセンサーと binary_sensor の試験（大分市 4420100、座標は大分市役所付近）。"""
import copy
import datetime as dt

from typhoon_fake import STORM, VPTA, body

H = dt.timedelta(hours=1)
P24 = "sensor.jma_weather_4420100_typhoon_prob_24h"
P5 = "sensor.jma_weather_4420100_typhoon_prob_5d"
D = "sensor.jma_weather_4420100_typhoon_distance"
S = "binary_sensor.jma_weather_4420100_typhoon_storm"
L = "sensor.jma_weather_4420100_volcano_level"
A = "binary_sensor.jma_weather_4420100_ashfall"


async def test_typhoon_sensors(hass, setup_typhoon_entry):
    entry, yfake, ynow = await setup_typhoon_entry()
    yfake.add("VPTW60", body(STORM, ynow["now"] - H, center=(33.3, 131.7)))
    yfake.add("VPTA50", VPTA.replace("<EventID>TC2001</EventID>", "<EventID>TC1725</EventID>"))
    await entry.runtime_data.typhoon.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(P24).state == "0"
    p5 = hass.states.get(P5)
    assert p5.state == "96"
    assert p5.attributes["unit_of_measurement"] == "%"
    assert p5.attributes["by_typhoon"] == {"TC1725": {"24h": 0, "5d": 96}}
    d = hass.states.get(D)
    assert 5 < float(d.state) < 20
    assert d.attributes["unit_of_measurement"] == "km"
    assert d.attributes["number"] == "1718" and d.attributes["name"] == "TALIM"
    assert d.attributes["pressure"] == 950 and d.attributes["max_wind"] == 45
    assert d.attributes["storm_radius_km"] == 150.0
    assert d.attributes["class"] == "台風(TY)"
    assert d.attributes["others"] == []
    s = hass.states.get(S)
    assert s.state == "on"
    assert s.attributes["device_class"] == "safety"


async def test_typhoon_none_unknown_distance(hass, setup_typhoon_entry):
    entry, yfake, ynow = await setup_typhoon_entry()
    assert hass.states.get(P24).state == "0"
    assert hass.states.get(P5).state == "0"
    assert hass.states.get(D).state == "unknown"
    assert hass.states.get(S).state == "off"


async def test_storm_binary_unknown_without_location(hass, setup_typhoon_entry):
    entry, yfake, ynow = await setup_typhoon_entry()

    async def _fail():
        raise OSError("no location")

    entry.runtime_data.typhoon._nowcast = type("X", (), {"async_location": staticmethod(_fail)})()
    await entry.runtime_data.typhoon.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(S).state == "unknown"


async def test_volcano_level_sensor(hass, setup_volcano_entry):
    entry, vfake, vnow = await setup_volcano_entry()
    st = hass.states.get(L)
    assert st.state == "0"  # 大分市役所から 60 km 以内に、一覧に載る火山は無い
    assert st.attributes["volcanoes"] == []
    kuju = copy.deepcopy(next(e for e in vfake.warn if e["eventId"] == "503"))
    kuju["eventId"] = "502"
    kuju["volcanoInfos"][0]["items"][0]["areas"] = [{"name": "九重山", "code": "502"}]
    kuju["volcanoInfos"][0]["items"][0]["code"] = "13"
    vfake.warn.append(kuju)
    await entry.runtime_data.volcano.async_refresh()
    await hass.async_block_till_done()
    st = hass.states.get(L)
    assert st.state == "3"
    v = st.attributes["volcanoes"][0]
    assert v["name"] == "九重山" and v["relation"] == "nearby" and v["level"] == 3


async def test_ashfall_binary(hass, setup_volcano_entry):
    entry, vfake, vnow = await setup_volcano_entry()
    assert hass.states.get(A).state == "off"
    entry.runtime_data.volcano._class20_code = "4620100"  # 鹿児島市として降灰予報を読む
    vfake.add("VFVO54", "vfvo54_old.xml")
    await entry.runtime_data.volcano.async_refresh()
    await hass.async_block_till_done()
    a = hass.states.get(A)
    assert a.state == "on"
    assert a.attributes["device_class"] == "safety"
    assert a.attributes["amount"] == "やや多量の降灰"
    assert a.attributes["volcano"] == "桜島"
    assert a.attributes["source"] == "forecast"
    assert a.attributes["until"] == "2021-05-14T13:31:00+09:00"


W = "sensor.jma_weather_4420100_volcano_watched"


async def test_volcano_watched_auto(hass, setup_volcano_entry):
    """Volcanoes within 60 km are named even when none is under a warning."""
    await setup_volcano_entry()
    st = hass.states.get(W)
    assert st.state == "鶴見岳・伽藍岳、由布岳、九重山"
    assert st.attributes["mode"] == "auto"
    assert {v["relation"] for v in st.attributes["volcanoes"]} == {"nearby"}
    assert hass.states.get(L).state == "0"  # the level still comes from warnings only


async def test_volcano_watched_selected(hass, setup_volcano_entry):
    entry, vfake, vnow = await setup_volcano_entry({"volcanoes": ["503", "312"]})
    st = hass.states.get(W)
    assert st.state == "阿蘇山、御嶽山"  # 御嶽山 has no warning but is still watched
    assert st.attributes["mode"] == "selected"
    assert st.attributes["volcanoes"][0]["name"] == "阿蘇山"
    assert hass.states.get(L).state == "2"
