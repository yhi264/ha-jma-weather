"""Pytest fixtures for jma_weather tests."""
import pathlib
import sys

import pytest

# custom_components/ を import パスに追加
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest_plugins = ["pytest_homeassistant_custom_component"]

# patch の対象を、HA の試験用の custom_components より先にこのリポジトリのもので読み込んでおく
import custom_components.jma_weather.coordinator  # noqa: E402,F401


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """全テストでカスタム統合を有効化。"""
    yield


@pytest.fixture(autouse=True)
def no_forecast_network():
    """予報・アメダスの取得をネットワークに出さない（各試験は _fetch_json を patch して材料を渡す）。"""
    from unittest.mock import patch

    async def _fail(*args, **kwargs):
        raise OSError("network disabled in tests")

    m = "custom_components.jma_weather.coordinator."
    with patch(m + "JmaForecastCoordinator._fetch_json", side_effect=_fail), patch(
        m + "JmaAmedasCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaAmedasCoordinator._fetch_text", side_effect=_fail):
        yield


@pytest.fixture
def setup_forecast_entry(hass):
    """東京（130000/130010）の地点を、予報の材料と固定の現在時刻で立ち上げる。"""
    import datetime as dt
    import json
    from unittest.mock import patch

    from homeassistant.helpers.update_coordinator import UpdateFailed
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.jma_weather.const import (
        CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_OFFICE, DOMAIN,
    )

    fx = pathlib.Path(__file__).parent / "fixtures"
    tables = {
        "forecast_area.json": json.loads((fx / "forecast_area_min.json").read_text()),
        "week_area.json": json.loads((fx / "week_area_min.json").read_text()),
    }
    fc = json.loads((fx / "forecast_130000.json").read_text())
    ov = json.loads((fx / "overview_130000.json").read_text())
    m = "custom_components.jma_weather.coordinator."
    warn = {"1310100": {"warnings": [], "count": 0, "summary": "なし", "has_special_warning": False,
                        "max_level": None, "report_datetime": "", "area_found": True}}

    async def _setup(now: dt.datetime):
        async def fetch(self, url):
            for k, v in tables.items():
                if url.endswith(k):
                    return v
            return ov if "overview_forecast" in url else fc

        entry = MockConfigEntry(
            domain=DOMAIN, title="JMA 千代田区", unique_id="1310100",
            data={CONF_OFFICE: "130000", CONF_CLASS20: "1310100",
                  CONF_CLASS10: "130010", CONF_AREA_NAME: "千代田区"},
        )
        entry.add_to_hass(hass)
        patches = [
            patch(m + "JmaWarningCoordinator._async_update_data", return_value=warn),
            patch(m + "JmaBosaiFeedCoordinator._async_update_data", side_effect=UpdateFailed("x")),
            patch(m + "JmaForecastCoordinator._fetch_json", fetch),
            patch(m + "JmaForecastCoordinator._now", lambda self: now),
        ]
        for p in patches:
            p.start()
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry, patches

    started = []

    async def wrapper(now):
        entry, patches = await _setup(now)
        started.extend(patches)
        return entry

    yield wrapper
    for p in started:
        p.stop()
