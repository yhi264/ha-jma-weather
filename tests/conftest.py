"""Pytest fixtures for jma_weather tests."""
import pathlib
import sys

import pytest

# custom_components/ を import パスに追加
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest_plugins = ["pytest_homeassistant_custom_component"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """全テストでカスタム統合を有効化。"""
    yield


@pytest.fixture(autouse=True)
def no_forecast_network():
    """予報の取得をネットワークに出さない（各試験は _fetch_json を patch して材料を渡す）。"""
    from unittest.mock import patch

    async def _fail(*args, **kwargs):
        raise OSError("network disabled in tests")

    with patch(
        "custom_components.jma_weather.coordinator.JmaForecastCoordinator._fetch_json",
        side_effect=_fail,
    ):
        yield
