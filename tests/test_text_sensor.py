"""文章の気象情報のセンサーと線状降水帯の binary_sensor の試験。"""
import datetime as dt

JST = dt.timezone(dt.timedelta(hours=9))
P = "sensor.jma_weather_4420100_info_pref"
R = "sensor.jma_weather_4420100_info_region"
S = "binary_sensor.jma_weather_4420100_senjo"


async def _refresh(hass, entry):
    await entry.runtime_data.text.async_refresh()
    await hass.async_block_till_done()


async def test_info_sensors(hass, setup_text_entry):
    entry, tfake, tnow = await setup_text_entry()
    st = hass.states.get(P)
    assert st.state == "大分県気象解説情報（大雨・落雷・突風）"
    assert st.attributes["tags"] == ["大雨", "落雷", "突風"]
    assert st.attributes["headline"] and st.attributes["summary"] and st.attributes["advice"]
    assert st.attributes["report_datetime"] == "2026-12-05T16:24:00+09:00"  # from the body fixture
    assert st.attributes["last_issue"] is False
    for k in ("areas", "info_type", "serial", "event_id", "notes"):
        assert k in st.attributes
    reg = hass.states.get(R)
    assert reg.state.startswith("大分県気象解説情報")  # body fixture is the same file
    assert reg.attributes["tags"]


async def test_info_none_after_24h(hass, setup_text_entry):
    entry, tfake, tnow = await setup_text_entry()
    tnow["now"] = tnow["now"] + dt.timedelta(hours=30)
    await _refresh(hass, entry)
    assert hass.states.get(P).state == "なし"
    assert hass.states.get(R).state == "なし"
    assert hass.states.get(P).attributes.get("headline") is None


async def test_senjo_on_off(hass, setup_text_entry):
    entry, tfake, tnow = await setup_text_entry()
    assert hass.states.get(S).state == "off"
    t = tnow["now"]
    tfake.rows.append({
        "controlTitle": "府県気象防災速報", "header": "VPBS50", "dataType": "xml",
        "headTitle": "大分県気象防災速報（線状降水帯直前予測）", "areaCodes": ["440000"],
        "jsonName": "20261206000500_0_VPBS50_440000", "reportDatetime": t.isoformat(),
        "infoTag": [{"name": "情報タグ", "condition": "線状降水帯直前"}],
        "areaTag": [{"code": "440010", "name": "中部"}],
        "senjouChokuzen": [{"class10Code": "440010",
                            "validTime": (t + dt.timedelta(hours=3)).astimezone(dt.UTC).isoformat()}],
    })
    await _refresh(hass, entry)
    st = hass.states.get(S)
    assert st.state == "on"
    assert st.attributes["kind"] == "線状降水帯直前"
    assert st.attributes["report_datetime"] == t.isoformat()
    assert dt.datetime.fromisoformat(st.attributes["until"]) == t + dt.timedelta(hours=3)
    assert st.attributes["headline"]
    tnow["now"] = t + dt.timedelta(hours=3, minutes=1)
    await _refresh(hass, entry)
    assert hass.states.get(S).state == "off"


async def test_state_truncated(hass, setup_text_entry):
    entry, tfake, tnow = await setup_text_entry()
    long = "あ" * 300
    real = entry.runtime_data.text.data
    entry.runtime_data.text.async_set_updated_data({**real, "pref": {**real["pref"], "title": long}})
    await hass.async_block_till_done()
    assert len(hass.states.get(P).state) == 255
