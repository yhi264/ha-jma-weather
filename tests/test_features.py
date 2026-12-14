"""見る項目（features）で作るもの・作らないものの試験（大分市 4420100）。"""
from homeassistant.helpers import entity_registry as er

P = "4420100"


def _ids(hass):
    return {e.entity_id for e in er.async_get(hass).entities.values() if f"_{P}" in e.entity_id}


async def test_only_warning(hass, setup_nowcast_entry):
    entry, fake = await setup_nowcast_entry({"features": []})
    ids = _ids(hass)
    assert f"sensor.jma_weather_{P}_warnings" in ids
    assert f"binary_sensor.jma_weather_{P}_kozui" in ids
    assert f"binary_sensor.jma_weather_{P}_tatsumaki" in ids
    for gone in (f"weather.jma_weather_{P}", f"sensor.jma_weather_{P}_ks_land",
                 f"sensor.jma_weather_{P}_volcano_level", f"sensor.jma_weather_{P}_kozui_level",
                 f"sensor.jma_weather_{P}_typhoon_distance", f"binary_sensor.jma_weather_{P}_ashfall",
                 f"binary_sensor.jma_weather_{P}_ks_alert"):
        assert gone not in ids, gone
    assert not any("_nc_" in i or "nowcast" in i for i in ids)
    assert not any("amedas" in i or "_am_" in i for i in ids)
    assert not any("_fc_" in i or "_info_" in i or "senjo" in i for i in ids)
    rt = entry.runtime_data
    assert rt.forecast is None and rt.amedas is None and rt.kikikuru is None
    assert rt.text is None and rt.typhoon is None and rt.volcano is None and rt.kozui is None
    assert fake.tile_calls() == []
    k = hass.states.get(f"binary_sensor.jma_weather_{P}_kozui")
    assert k.state == "off" and k.attributes["rivers"] == []


async def test_kikikuru_without_nowcast(hass, setup_kikikuru_entry):
    entry, kfake = await setup_kikikuru_entry({"features": ["kikikuru"]})
    ids = _ids(hass)
    assert f"sensor.jma_weather_{P}_ks_land" in ids
    assert not any("_nc_" in i for i in ids)
    assert hass.states.get(f"sensor.jma_weather_{P}_ks_land").state == "0"
    nc = entry.runtime_data.nowcast
    assert nc.data is None  # never refreshed


async def test_volcano_only(hass, setup_volcano_entry):
    entry, vfake, _ = await setup_volcano_entry({"features": ["volcano"]})
    ids = _ids(hass)
    assert f"sensor.jma_weather_{P}_volcano_watched" in ids
    assert hass.states.get(f"sensor.jma_weather_{P}_volcano_watched").state == "鶴見岳・伽藍岳、由布岳、九重山"


async def test_forecast_without_amedas(hass, setup_nowcast_entry):
    entry, _ = await setup_nowcast_entry({"features": ["forecast"]})
    ids = _ids(hass)
    assert f"weather.jma_weather_{P}" in ids
    assert hass.states.get(f"weather.jma_weather_{P}") is not None
    assert entry.runtime_data.amedas is None


async def test_all_by_default(hass, setup_nowcast_entry):
    entry, _ = await setup_nowcast_entry()
    rt = entry.runtime_data
    assert rt.features == {"forecast", "amedas", "nowcast", "kikikuru", "kozui", "text", "typhoon", "volcano"}
    assert f"sensor.jma_weather_{P}_volcano_level" in _ids(hass)


async def _set_features(hass, entry, feats):
    hass.config_entries.async_update_entry(entry, options={**entry.options, "features": feats})
    await hass.async_block_till_done()


async def test_removed_after_turning_off_and_back(hass, setup_volcano_entry):
    entry, _, _ = await setup_volcano_entry()
    vl = f"sensor.jma_weather_{P}_volcano_level"
    assert vl in _ids(hass)
    await _set_features(hass, entry, ["forecast"])
    ids = _ids(hass)
    assert vl not in ids
    assert f"binary_sensor.jma_weather_{P}_ashfall" not in ids
    assert f"weather.jma_weather_{P}" in ids
    assert f"sensor.jma_weather_{P}_warnings" in ids
    assert f"binary_sensor.jma_weather_{P}_kozui" in ids
    await _set_features(hass, entry, ["forecast", "volcano"])
    assert vl in _ids(hass)
    assert hass.states.get(vl) is not None


async def test_disabled_entity_kept(hass, setup_volcano_entry):
    entry, _, _ = await setup_volcano_entry()
    reg = er.async_get(hass)
    w = f"sensor.jma_weather_{P}_volcano_watched"
    reg.async_update_entity(w, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    await _set_features(hass, entry, ["volcano"])
    e = reg.async_get(w)
    assert e is not None and e.disabled_by is er.RegistryEntryDisabler.USER


async def test_no_prune_when_a_platform_failed(hass, setup_volcano_entry):
    from unittest.mock import patch
    entry, _, _ = await setup_volcano_entry()
    vl = f"sensor.jma_weather_{P}_volcano_level"
    with patch("custom_components.jma_weather.weather.async_setup_entry", side_effect=RuntimeError("x")):
        await _set_features(hass, entry, ["forecast"])
    assert vl in _ids(hass)  # kept: the weather platform did not report back
