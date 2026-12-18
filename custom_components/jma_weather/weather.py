"""天気予報の weather エンティティ（地点ごとに 1 つ）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.weather import (
    Forecast,
    SingleCoordinatorWeatherEntity,
    WeatherEntityFeature,
)
import datetime as dt

from homeassistant.const import UnitOfPressure, UnitOfSpeed, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import JmaConfigEntry
from .const import CONF_AREA_NAME, CONF_CLASS20, DOMAIN
from .coordinator import JmaForecastCoordinator
from .device import jma_device_info
from .amedas_parse import wind_dir
from .forecast_parse import blend_today, day_for

FORECAST_DAYS = 7
# これより古いアメダスの観測は「いまの値」に使わない
AMEDAS_MAX_AGE = dt.timedelta(hours=1)


async def async_setup_entry(
    hass: HomeAssistant, entry: JmaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    if "forecast" in entry.runtime_data.features:
        entity = JmaWeather(entry)
        entry.runtime_data.unique_ids.add(entity.unique_id)
        async_add_entities([entity])
    entry.runtime_data.platforms_ready.add("weather")


class JmaWeather(SingleCoordinatorWeatherEntity[JmaForecastCoordinator]):
    """気象庁の短期・週間予報（日ごと）。"""

    _attr_has_entity_name = True
    _attr_name = "天気予報"
    _attr_attribution = "気象庁"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_supported_features = WeatherEntityFeature.FORECAST_DAILY

    def __init__(self, entry: JmaConfigEntry) -> None:
        super().__init__(entry.runtime_data.forecast)
        self._class20 = entry.data[CONF_CLASS20]
        self._area_name = entry.data.get(CONF_AREA_NAME, "")
        self._attr_unique_id = f"{entry.entry_id}_weather"
        self.entity_id = f"weather.{DOMAIN}_{self._class20}"
        self._attr_device_info = jma_device_info(entry)
        self._amedas = entry.runtime_data.amedas

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # いまの値はアメダスのコーディネーターから。その更新でも書き直す
        if self._amedas is not None:
            self.async_on_remove(self._amedas.async_add_listener(self._handle_coordinator_update))

    def _amedas_data(self) -> dict | None:
        if self._amedas is None:  # AMeDAS is not watched here: the forecast alone
            return None
        data = self._amedas.data if self._amedas.last_update_success else None
        if not data or data.get("observed_at") is None:
            return None
        if self.coordinator._now() - data["observed_at"] > AMEDAS_MAX_AGE:
            return None
        return data

    def _current(self, key: str):
        data = self._amedas_data()
        if data is None:
            return None
        return ((data.get("values") or {}).get(key) or {}).get("value")

    @property
    def native_temperature(self) -> float | None:
        return self._current("temp")

    @property
    def humidity(self) -> float | None:
        return self._current("humidity")

    @property
    def native_wind_speed(self) -> float | None:
        return self._current("wind")

    @property
    def wind_bearing(self) -> float | None:
        return wind_dir(self._current("windDirection"))[1]

    @property
    def native_pressure(self) -> float | None:
        return self._current("normalPressure")

    def _days(self) -> list[dict]:
        return ((self.coordinator.data or {}).get("forecast") or {}).get("days") or []

    def _today(self) -> dict | None:
        return day_for(self._days(), self.coordinator._now().date(), 0)

    def _today_temps(self, d: dict) -> dict[str, tuple[float | None, str | None]]:
        """今日の欄の最高・最低（予報とアメダスの今日の実測から。blend_today）。"""
        now = self.coordinator._now()
        data = self._amedas_data() or {}
        values = data.get("values") or {}

        def today_value(key: str) -> float | None:
            # 0:00 の観測は前日のもの（parse_point が最高・最低を外す）。日付が今日の観測だけを使う
            v = values.get(key) or {}
            at = v.get("observed_at")
            if at is None or at.astimezone(now.tzinfo).date() != now.date():
                return None
            return v.get("value")

        obs_max, obs_min = today_value("maxTemp"), today_value("minTemp")
        return blend_today(d.get("temp_max"), d.get("temp_min"), obs_max, obs_min, now)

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
            **{f"today_{k}_source": v[1] for k, v in self._today_temps(d).items()},
            **self._amedas_attrs(),
        }

    def _amedas_attrs(self) -> dict[str, Any]:
        data = self._amedas_data()
        if data is None:
            return {}
        return {
            "observed_at": data["observed_at"].isoformat(),
            "amedas_station": (data.get("station") or {}).get("name"),
        }

    @callback
    def _async_forecast_daily(self) -> list[Forecast] | None:
        today = self.coordinator._now().date()
        out: list[Forecast] = []
        for d in self._days():
            if d["date"] < today.isoformat():
                continue
            hi, lo = d["temp_max"], d["temp_min"]
            if d["date"] == today.isoformat():
                t = self._today_temps(d)
                hi, lo = t["temp_max"][0], t["temp_min"][0]
            out.append(Forecast(
                datetime=f"{d['date']}T00:00:00+09:00",
                condition=d["condition"],
                native_temperature=hi,
                native_templow=lo,
                precipitation_probability=d["pop_max"],
            ))
            if len(out) >= FORECAST_DAYS:
                break
        return out
