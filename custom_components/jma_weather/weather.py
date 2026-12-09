"""天気予報の weather エンティティ（地点ごとに 1 つ）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.weather import (
    Forecast,
    SingleCoordinatorWeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import JmaConfigEntry
from .const import CONF_AREA_NAME, CONF_CLASS20, DOMAIN
from .coordinator import JmaForecastCoordinator
from .device import jma_device_info
from .forecast_parse import day_for

FORECAST_DAYS = 7


async def async_setup_entry(
    hass: HomeAssistant, entry: JmaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([JmaWeather(entry)])


class JmaWeather(SingleCoordinatorWeatherEntity[JmaForecastCoordinator]):
    """気象庁の短期・週間予報（日ごと）。"""

    _attr_has_entity_name = True
    _attr_name = "天気予報"
    _attr_attribution = "気象庁"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = WeatherEntityFeature.FORECAST_DAILY

    def __init__(self, entry: JmaConfigEntry) -> None:
        super().__init__(entry.runtime_data.forecast)
        self._class20 = entry.data[CONF_CLASS20]
        self._area_name = entry.data.get(CONF_AREA_NAME, "")
        self._attr_unique_id = f"{entry.entry_id}_weather"
        self.entity_id = f"weather.{DOMAIN}_{self._class20}"
        self._attr_device_info = jma_device_info(entry)

    def _days(self) -> list[dict]:
        return ((self.coordinator.data or {}).get("forecast") or {}).get("days") or []

    def _today(self) -> dict | None:
        return day_for(self._days(), self.coordinator._now().date(), 0)

    @property
    def condition(self) -> str | None:
        d = self._today()
        return d["condition"] if d else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        fc = data.get("forecast") or {}
        ov = data.get("overview") or {}
        d = self._today() or {}
        return {
            "weather_text": d.get("weather_text"),
            "wind": d.get("wind"),
            "wave": d.get("wave"),
            "overview_headline": ov.get("headline"),
            "overview_text": ov.get("text"),
            "report_datetime": fc.get("report_datetime"),
            "area_name": self._area_name,
        }

    @callback
    def _async_forecast_daily(self) -> list[Forecast] | None:
        today = self.coordinator._now().date()
        out: list[Forecast] = []
        for d in self._days():
            if d["date"] < today.isoformat():
                continue
            out.append(Forecast(
                datetime=f"{d['date']}T00:00:00+09:00",
                condition=d["condition"],
                native_temperature=d["temp_max"],
                native_templow=d["temp_min"],
                precipitation_probability=d["pop_max"],
            ))
            if len(out) >= FORECAST_DAYS:
                break
        return out
