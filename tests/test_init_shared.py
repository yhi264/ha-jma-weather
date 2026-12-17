from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant.common import MockConfigEntry

from custom_components.jma_weather.const import (
    DOMAIN, CONF_OFFICE, CONF_CLASS20, CONF_CLASS10, CONF_AREA_NAME,
)

_W = {"4020300": {"warnings": [], "count": 0, "summary": "なし",
                  "has_special_warning": False, "max_level": None, "report_datetime": ""},
      "4420600": {"warnings": [], "count": 0, "summary": "なし",
                  "has_special_warning": False, "max_level": None, "report_datetime": ""}}
_BOSAI = {"tatsumaki": {"active": False, "info_type": "", "report_datetime": "", "headline": "", "valid_until": ""},
          "kirokuame": {"active": False, "info_type": "", "report_datetime": "", "headline": ""}}


def _entry(class20):
    return MockConfigEntry(
        domain=DOMAIN, title=f"JMA {class20}", unique_id=class20,
        data={CONF_OFFICE: "400000", CONF_CLASS20: class20,
              CONF_CLASS10: "400040", CONF_AREA_NAME: "地点"},
    )


async def test_two_entries_share_one_warning_coordinator(hass):
    e1 = _entry("4020300"); e1.add_to_hass(hass)
    e2 = _entry("4420600"); e2.add_to_hass(hass)
    with patch(
        "custom_components.jma_weather.coordinator.JmaWarningCoordinator._async_update_data",
        return_value=_W,
    ), patch(
        "custom_components.jma_weather.coordinator.JmaBosaiFeedCoordinator._async_update_data",
        return_value=_BOSAI,
    ):
        # HA sets up all entries in the domain when the first is set up
        assert await hass.config_entries.async_setup(e1.entry_id)
        await hass.async_block_till_done()
        # e2 is set up automatically when integration initialises
        assert e1.state is ConfigEntryState.LOADED
        assert e2.state is ConfigEntryState.LOADED

        assert e1.runtime_data.warning is e2.runtime_data.warning  # 共有
        shared = e1.runtime_data.warning
        assert {"4020300", "4420600"}.issubset(shared._areas)

        assert await hass.config_entries.async_unload(e1.entry_id)
        await hass.async_block_till_done()
        assert "4020300" not in shared._areas
        assert shared.has_areas() is True

        hass.data[DOMAIN]["river"] = {"u": ("x", 0.0)}
        hass.data[DOMAIN]["river_locks"] = {}
        assert await hass.config_entries.async_unload(e2.entry_id)
        await hass.async_block_till_done()
        assert hass.data.get(DOMAIN, {}).get("warning") is None
        # shared stores go with the last entry
        assert "river" not in hass.data[DOMAIN] and "river_locks" not in hass.data[DOMAIN]


async def test_reloading_first_entry_keeps_shared_warning_coordinator_running(hass):
    """共有の警報 coordinator を作った地点を reload しても、全地点の警報の更新が止まらない（2026-12-11 の本番の停止）。"""
    e1 = _entry("4020300"); e1.add_to_hass(hass)
    e2 = _entry("4420600"); e2.add_to_hass(hass)
    with patch(
        "custom_components.jma_weather.coordinator.JmaWarningCoordinator._async_update_data",
        return_value=_W,
    ), patch(
        "custom_components.jma_weather.coordinator.JmaBosaiFeedCoordinator._async_update_data",
        return_value=_BOSAI,
    ):
        assert await hass.config_entries.async_setup(e1.entry_id)
        await hass.async_block_till_done()
        shared = e1.runtime_data.warning
        # 作った地点に結び付けない（結び付けると、その地点の unload で async_shutdown が呼ばれる）
        assert shared.config_entry is None

        assert await hass.config_entries.async_reload(e1.entry_id)
        await hass.async_block_till_done()
        assert e1.runtime_data.warning is shared
        assert shared._shutdown_requested is False
        assert shared._unsub_refresh is not None  # 次の定期更新が予定されている

        assert await hass.config_entries.async_unload(e1.entry_id)
        assert await hass.config_entries.async_unload(e2.entry_id)
        await hass.async_block_till_done()
        # 最後の地点が外れたら自分で止める
        assert shared._shutdown_requested is True
        assert hass.data.get(DOMAIN, {}).get("warning") is None
