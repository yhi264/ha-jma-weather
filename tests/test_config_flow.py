import json
import pathlib
from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType

from custom_components.jma_weather.const import DOMAIN, CONF_OFFICE, CONF_CLASS20

FIX = pathlib.Path(__file__).parent / "fixtures"
AREA = json.loads((FIX / "area_min.json").read_text(encoding="utf-8"))


async def test_full_flow(hass):
    with patch("custom_components.jma_weather.config_flow.fetch_area", return_value=AREA), \
         patch("custom_components.jma_weather.config_flow._test_warning", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "office"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_OFFICE: "400000"}
        )
        assert result["step_id"] == "municipality"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLASS20: "4020300"}
        )
        # 座標確認ステップ
        assert result["step_id"] == "location"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"latitude": 33.5904, "longitude": 130.4017}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_CLASS20] == "4020300"
        assert result["data"]["class10_code"] == "400040"


async def test_duplicate_aborts(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    MockConfigEntry(domain=DOMAIN, unique_id="4020300", data={}).add_to_hass(hass)
    with patch("custom_components.jma_weather.config_flow.fetch_area", return_value=AREA), \
         patch("custom_components.jma_weather.config_flow._test_warning", return_value=True):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_OFFICE: "400000"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CLASS20: "4020300"})
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


async def test_options_flow(hass):
    from unittest.mock import patch
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.jma_weather.const import CONF_SCAN_INTERVAL

    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="4020300",
        data={CONF_OFFICE: "400000", CONF_CLASS20: "4020300",
              "class10_code": "400040", "area_name": "久留米市",
              "latitude": 33.5904, "longitude": 130.4017},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.jma_weather.coordinator.JmaWarningCoordinator._async_update_data",
        return_value={"warnings": [], "count": 0, "summary": "なし",
                      "has_special_warning": False, "report_datetime": "", "area_found": True},
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SCAN_INTERVAL: 600}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL] == 600


def _options_entry(hass, options=None):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="4420100",
        data={CONF_OFFICE: "440000", CONF_CLASS20: "4420100",
              "class10_code": "440010", "area_name": "大分市",
              "latitude": 33.2, "longitude": 131.6},
        options=options or {},
    )
    entry.add_to_hass(hass)
    return entry


_TABLES = {
    "https://www.jma.go.jp/bosai/amedas/const/amedastable.json":
        json.loads((FIX / "amedastable_min.json").read_text(encoding="utf-8")),
    "https://www.jma.go.jp/bosai/forecast/const/forecast_area.json":
        json.loads((FIX / "forecast_area_min.json").read_text(encoding="utf-8")),
}


async def _fake_fetch(hass, url):
    return _TABLES[url]


async def _fail_fetch(hass, url):
    raise OSError("down")


async def test_options_station_choices(hass):
    entry = _options_entry(hass)
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    key = next(k for k in schema if str(k) == "amedas_station")
    choices = schema[key].container
    assert choices["auto"] == "自動（大分）"
    assert "83216" in choices and "83051" in choices
    assert not any(c.startswith("82") for c in choices)


async def test_options_keeps_current_station_outside_pref(hass):
    entry = _options_entry(hass, {"scan_interval": 300, "amedas_station": "82306"})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    key = next(k for k in schema if str(k) == "amedas_station")
    assert "82306" in schema[key].container
    assert key.default() == "82306"


async def test_options_save_keeps_scan_interval(hass):
    entry = _options_entry(hass, {"scan_interval": 900})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 900, "amedas_station": "83216"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == {"scan_interval": 900, "amedas_station": "83216"}


async def test_options_without_tables(hass):
    entry = _options_entry(hass, {"scan_interval": 300, "amedas_station": "83051"})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fail_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        assert not any(str(k) == "amedas_station" for k in result["data_schema"].schema)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 600}
        )
        await hass.async_block_till_done()
    assert dict(entry.options) == {"scan_interval": 600, "amedas_station": "83051"}
