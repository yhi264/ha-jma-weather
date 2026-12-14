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
        assert result["step_id"] == "features"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"features": ["forecast", "volcano"]}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_CLASS20] == "4020300"
        assert result["data"]["class10_code"] == "400040"
        assert result["options"]["features"] == ["forecast", "volcano"]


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
    "https://www.jma.go.jp/bosai/volcano/const/volcano_list.json":
        json.loads((FIX / "volcano_list_min.json").read_text(encoding="utf-8")),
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
    assert dict(entry.options) == {"scan_interval": 900, "amedas_station": "83216",
                                  "nowcast_custom_location": False, "nowcast_rain_threshold": "1",
                                  "kikikuru_radius_km": 2.0, "features": ALL}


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
    assert dict(entry.options) == {"scan_interval": 600, "amedas_station": "83051",
                                  "nowcast_custom_location": False, "nowcast_rain_threshold": "1",
                                  "kikikuru_radius_km": 2.0, "features": ALL}


def _key(result, name):
    return next(k for k in result["data_schema"].schema if str(k) == name)


async def test_options_location_default_is_station(hass):
    hass.config.latitude, hass.config.longitude = 35.0, 135.0
    entry = _options_entry(hass)
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    loc = _key(result, "nowcast_location").default()
    assert abs(loc["latitude"] - (33 + 14.1 / 60)) < 1e-6
    assert abs(loc["longitude"] - (131 + 37.1 / 60)) < 1e-6
    assert _key(result, "nowcast_custom_location").default() is False
    assert _key(result, "nowcast_rain_threshold").default() == "1"


async def test_options_location_default_is_saved(hass):
    entry = _options_entry(hass, {"nowcast_custom_location": True,
                                  "nowcast_location": {"latitude": 35.6895, "longitude": 139.6917}})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert _key(result, "nowcast_location").default() == {"latitude": 35.6895, "longitude": 139.6917}
    assert _key(result, "nowcast_custom_location").default() is True


async def test_options_save_without_custom_drops_location(hass):
    entry = _options_entry(hass, {"scan_interval": 300, "nowcast_custom_location": True,
                                  "nowcast_location": {"latitude": 35.6895, "longitude": 139.6917}})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 300, "nowcast_custom_location": False,
            "nowcast_location": {"latitude": 33.2382, "longitude": 131.6126}})
        await hass.async_block_till_done()
    assert "nowcast_location" not in entry.options
    assert entry.options["nowcast_custom_location"] is False


async def test_options_save_custom_location(hass):
    entry = _options_entry(hass)
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 300, "nowcast_custom_location": True,
            "nowcast_location": {"latitude": 33.2382, "longitude": 131.6126, "radius": 100}})
        await hass.async_block_till_done()
    assert entry.options["nowcast_location"] == {"latitude": 33.2382, "longitude": 131.6126}


async def test_options_threshold_saved(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "amedas_station": "83051"})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 900, "nowcast_rain_threshold": "0"})
        await hass.async_block_till_done()
    assert entry.options["nowcast_rain_threshold"] == "0"
    assert entry.options["scan_interval"] == 900 and entry.options["amedas_station"] == "83051"


async def test_options_without_tables_hides_location(hass):
    entry = _options_entry(hass)
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fail_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    names = {str(k) for k in result["data_schema"].schema}
    assert "nowcast_location" not in names and "nowcast_custom_location" not in names
    assert "nowcast_rain_threshold" in names


async def test_options_radius_saved(hass):
    entry = _options_entry(hass, {"scan_interval": 900})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 900, "kikikuru_radius_km": 3.5})
        await hass.async_block_till_done()
    assert entry.options["kikikuru_radius_km"] == 3.5


async def test_options_radius_default(hass):
    entry = _options_entry(hass)
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert _key(result, "kikikuru_radius_km").default() == 2.0
    entry2 = _options_entry(hass, {"kikikuru_radius_km": 5.0})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fail_fetch):
        result = await hass.config_entries.options.async_init(entry2.entry_id)
    assert _key(result, "kikikuru_radius_km").default() == 5.0


async def test_options_radius_kept(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "kikikuru_radius_km": 4.0})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        flow_id = result["flow_id"]
        result = await hass.config_entries.options.async_configure(flow_id, {"scan_interval": 900})
        await hass.async_block_till_done()
    assert entry.options["kikikuru_radius_km"] == 4.0


async def test_options_rivers(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "amedas_station": "83051"})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        sel = result["data_schema"].schema[_key(result, "kozui_rivers")]
        opts = {o["value"]: o["label"] for o in sel.config["options"]}
        assert len(opts) == 338
        assert opts["890904000300"] == "牛津川（九州）"
        assert sel.config["multiple"] is True
        assert _key(result, "kozui_rivers").description["suggested_value"] == []
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 900, "kozui_rivers": ["890904000100", "890906000104"]})
        await hass.async_block_till_done()
    assert entry.options["kozui_rivers"] == ["890904000100", "890906000104"]
    assert entry.options["scan_interval"] == 900
    assert entry.options["amedas_station"] == "83051"


async def test_options_rivers_default_is_saved(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "kozui_rivers": ["890904000100"]})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert _key(result, "kozui_rivers").description["suggested_value"] == ["890904000100"]


async def test_options_rivers_can_be_cleared(hass):
    """An empty selection (the key left out by the form) goes back to prefecture mode."""
    entry = _options_entry(hass, {"scan_interval": 900, "kozui_rivers": ["890904000100"]})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"scan_interval": 900})
        await hass.async_block_till_done()
    assert "kozui_rivers" not in entry.options


async def test_options_volcanoes(hass):
    entry = _options_entry(hass, {"scan_interval": 900})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        sel = result["data_schema"].schema[_key(result, "volcanoes")]
        opts = {o["value"]: o["label"] for o in sel.config["options"]}
        assert opts["503"] == "阿蘇山"
        assert sel.config["multiple"] is True
        assert _key(result, "volcanoes").description["suggested_value"] == []
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 900, "volcanoes": ["503"]})
        await hass.async_block_till_done()
    assert entry.options["volcanoes"] == ["503"]


async def test_options_volcanoes_can_be_cleared(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "volcanoes": ["503"]})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert _key(result, "volcanoes").description["suggested_value"] == ["503"]
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"scan_interval": 900})
        await hass.async_block_till_done()
    assert "volcanoes" not in entry.options


async def test_options_volcanoes_hidden_without_list(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "volcanoes": ["503"]})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fail_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert not any(str(k) == "volcanoes" for k in result["data_schema"].schema)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"scan_interval": 900})
        await hass.async_block_till_done()
    assert entry.options["volcanoes"] == ["503"]  # kept when the field could not be shown


async def test_options_shows_watched(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "kozui_rivers": ["890904000100"], "volcanoes": ["503"]})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    ph = result["description_placeholders"]
    assert ph["rivers"] == "六角川"
    assert ph["volcanoes"] == "阿蘇山"


async def test_options_shows_watched_defaults(hass):
    entry = _options_entry(hass, {"scan_interval": 900})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    ph = result["description_placeholders"]
    assert ph["rivers"] == "大分県の指定河川すべて"
    assert ph["volcanoes"] == "自動（市町村が対象の火山と 60 km 以内の火山）"


ALL = ["forecast", "amedas", "nowcast", "kikikuru", "kozui", "text", "typhoon", "volcano"]


async def test_features_default_all(hass):
    with patch("custom_components.jma_weather.config_flow.fetch_area", return_value=AREA), \
         patch("custom_components.jma_weather.config_flow._test_warning", return_value=True):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_OFFICE: "400000"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CLASS20: "4020300"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"latitude": 33.5904, "longitude": 130.4017})
        key = _key(result, "features")
        assert key.default() == ALL
        sel = result["data_schema"].schema[key]
        assert [o for o in sel.config["options"]] == ALL
        assert sel.config["multiple"] is True
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["options"]["features"] == ALL


async def test_options_features(hass):
    entry = _options_entry(hass, {"scan_interval": 900})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert _key(result, "features").default() == ALL
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 900, "features": ["amedas"]})
        await hass.async_block_till_done()
    assert entry.options["features"] == ["amedas"]
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert _key(result, "features").default() == ["amedas"]
        result = await hass.config_entries.options.async_configure(result["flow_id"], {
            "scan_interval": 900, "features": []})
        await hass.async_block_till_done()
    assert entry.options["features"] == []


def test_enabled_features():
    from custom_components.jma_weather.const import enabled_features
    assert enabled_features({}) == set(ALL)
    assert enabled_features({"features": ["x", "amedas"]}) == {"amedas"}
    assert enabled_features({"features": []}) == set()


async def test_options_shows_not_watched(hass):
    entry = _options_entry(hass, {"scan_interval": 900, "features": ["forecast"]})
    with patch("custom_components.jma_weather.config_flow._fetch_json_url", _fake_fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    ph = result["description_placeholders"]
    assert ph["rivers"] == "見ていません" and ph["volcanoes"] == "見ていません"
