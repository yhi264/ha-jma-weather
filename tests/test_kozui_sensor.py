"""指定河川洪水予報のセンサーと binary_sensor の試験（大分市 4420100、office 440000）。"""
import datetime as dt

from kozui_fake import NOW

LV = "sensor.jma_weather_4420100_kozui_level"
KZ = "binary_sensor.jma_weather_4420100_kozui"


async def _refresh(hass, entry):
    await entry.runtime_data.kozui.async_refresh()
    await hass.async_block_till_done()


async def test_level_sensor(hass, setup_kozui_entry):
    entry, kfake, _ = await setup_kozui_entry()
    kfake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    await _refresh(hass, entry)
    s = hass.states.get(LV)
    assert s.state == "2"
    assert s.attributes["rivers"][0]["name"] == "筑後川上中流部"
    assert s.attributes["mode"] == "prefecture"
    assert s.attributes["watched"] == []


async def test_kozui_binary_on_from_river(hass, setup_kozui_entry):
    entry, kfake, _ = await setup_kozui_entry()
    kfake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    await _refresh(hass, entry)
    b = hass.states.get(KZ)
    assert b.state == "on"
    assert len(b.attributes["rivers"]) == 1
    assert b.attributes["level"] == 2
    assert b.attributes["status"] == "レベル２氾濫注意報"  # K-2: the river's kind


async def test_kozui_binary_off_when_released(hass, setup_kozui_entry):
    entry, kfake, _ = await setup_kozui_entry()
    kfake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    await _refresh(hass, entry)
    assert hass.states.get(KZ).state == "on"
    kfake.add("vxko_release_chikugo.xml")
    await _refresh(hass, entry)
    assert hass.states.get(KZ).state == "off"
    assert hass.states.get(KZ).attributes["level"] is None
    assert hass.states.get(KZ).attributes["status"] == "なし"
    assert hass.states.get(LV).state == "0"


async def test_kozui_binary_keeps_warning_logic_on_failure(hass, setup_kozui_entry):
    entry, kfake, _ = await setup_kozui_entry()
    kfake.fail_feed = True
    await _refresh(hass, entry)
    assert not entry.runtime_data.kozui.last_update_success
    assert hass.states.get(KZ).state == "off"
    assert hass.states.get(LV).state == "unknown"


async def test_selected_rivers_option(hass, setup_kozui_entry):
    entry, kfake, _ = await setup_kozui_entry({"kozui_rivers": ["890904000100"]})
    kfake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    kfake.add("vxko_lv3_rokkaku.xml", office="410000", when=NOW - dt.timedelta(hours=5))
    await _refresh(hass, entry)
    s = hass.states.get(LV)
    assert s.state == "3"
    assert s.attributes["mode"] == "selected"
    assert s.attributes["watched"] == ["六角川"]


async def test_kozui_binary_keeps_rivers_during_failure(hass, setup_kozui_entry):
    """Ruling: a transient fetch failure does not turn the flood binary_sensor off."""
    entry, kfake, _ = await setup_kozui_entry()
    kfake.add("vxko_lv2_chikugo.xml", when=NOW - dt.timedelta(hours=6))
    await _refresh(hass, entry)
    assert hass.states.get(KZ).state == "on"
    kfake.fail_feed = True
    await _refresh(hass, entry)
    assert hass.states.get(KZ).state == "on"
    assert hass.states.get(LV).state == "unknown"


WT = "sensor.jma_weather_4420100_kozui_watched"


async def test_watched_prefecture(hass, setup_kozui_entry):
    await setup_kozui_entry()
    s = hass.states.get(WT)
    assert s.state == "大分県の指定河川すべて"
    assert s.attributes["mode"] == "prefecture"
    assert s.attributes["prefecture"] == "大分県"
    assert s.attributes["rivers"] == []


async def test_watched_selected(hass, setup_kozui_entry):
    await setup_kozui_entry({"kozui_rivers": ["890904000100", "890906000104"]})
    s = hass.states.get(WT)
    assert s.state == "六角川、筑後川上中流部"
    assert s.attributes["mode"] == "selected"
    assert s.attributes["codes"] == ["890904000100", "890906000104"]


def test_watched_text_is_cut():
    from custom_components.jma_weather.kozui_entities import join_names
    names = [f"とても長い名前の川{i:03d}" for i in range(40)]
    out = join_names(names)
    assert len(out) <= 255
    shown = out.count("、") + 1
    assert out.endswith(f" ほか{40 - shown}")
    assert join_names([]) == "なし"
