from unittest.mock import patch

from pytest_homeassistant.common import MockConfigEntry

from custom_components.jma_weather.const import (
    DOMAIN, CONF_OFFICE, CONF_CLASS20, CONF_CLASS10, CONF_AREA_NAME,
)

_WARN = {"warnings": [], "count": 0, "summary": "なし",
         "has_special_warning": False, "report_datetime": "", "area_found": True}
_BOSAI = {
    "tatsumaki": {"active": False, "info_type": "", "report_datetime": "", "headline": "", "valid_until": ""},
    "kirokuame": {"active": False, "info_type": "", "report_datetime": "", "headline": ""},
}


async def _setup(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, title="JMA 久留米市", unique_id="4020300",
        data={CONF_OFFICE: "400000", CONF_CLASS20: "4020300",
              CONF_CLASS10: "400040", CONF_AREA_NAME: "久留米市"},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.jma_weather.coordinator.JmaWarningCoordinator._async_update_data",
        return_value=_WARN,
    ), patch(
        "custom_components.jma_weather.coordinator.JmaBosaiFeedCoordinator._async_update_data",
        return_value=_BOSAI,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def test_no_doshakei_entity(hass):
    """0.12.0: 土砂災害警戒情報（VXWW50）は警報の dosha と重なるので作らない。"""
    from homeassistant.helpers import entity_registry as er
    await _setup(hass)
    ids = [e.entity_id for e in er.async_get(hass).entities.values()]
    assert "binary_sensor.jma_weather_4020300_tatsumaki" in ids
    assert not any(i.endswith("_doshakei") for i in ids)
    assert hass.states.get("binary_sensor.jma_weather_4020300_dosha") is not None


async def test_tatsumaki_off(hass):
    await _setup(hass)
    state = hass.states.get("binary_sensor.jma_weather_4020300_tatsumaki")
    assert state is not None
    assert state.state == "off"


async def test_kirokuame_present(hass):
    await _setup(hass)
    assert hass.states.get("binary_sensor.jma_weather_4020300_kirokuame") is not None


async def test_old_doshakei_entity_removed_on_upgrade(hass):
    """0.11.x から上げたとき、登録に残っている doshakei のエンティティを消す。"""
    from homeassistant.helpers import entity_registry as er
    entry = MockConfigEntry(
        domain=DOMAIN, title="JMA 久留米市", unique_id="4020300",
        data={CONF_OFFICE: "400000", CONF_CLASS20: "4020300",
              CONF_CLASS10: "400040", CONF_AREA_NAME: "久留米市"},
    )
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    old = reg.async_get_or_create(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_doshakei",
        suggested_object_id="jma_weather_4020300_doshakei", config_entry=entry,
    )
    assert reg.async_get(old.entity_id) is not None
    with patch(
        "custom_components.jma_weather.coordinator.JmaWarningCoordinator._async_update_data",
        return_value=_WARN,
    ), patch(
        "custom_components.jma_weather.coordinator.JmaBosaiFeedCoordinator._async_update_data",
        return_value=_BOSAI,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert reg.async_get(old.entity_id) is None
    assert reg.async_get("binary_sensor.jma_weather_4020300_tatsumaki") is not None
