"""アメダスのセンサーと雨の binary_sensor（地点ごと）。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    UnitOfLength,
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .amedas_parse import weather_name, wind_dir
from .const import CONF_CLASS20, DOMAIN
from .device import jma_device_info


@dataclass(frozen=True, kw_only=True)
class JmaAmedasDescription(SensorEntityDescription):
    """source: data["values"] のキー。value_fn があればそれで値を作る。"""

    source: str
    value_fn: Callable[[Any], Any] | None = None
    attrs_fn: Callable[[dict], dict] | None = None


def _num(key, name, source, unit, device_class, enabled, state_class=SensorStateClass.MEASUREMENT,
         attrs_fn=None):
    return JmaAmedasDescription(
        key=key, name=name, source=source, native_unit_of_measurement=unit,
        device_class=device_class, state_class=state_class,
        # 単位系の既定（風は km/h など）に換算させず、気象庁の単位のまま出す
        suggested_unit_of_measurement=unit,
        entity_registry_enabled_default=enabled, attrs_fn=attrs_fn,
    )


def _iso(t) -> str | None:
    return t.isoformat() if t is not None else None


def _time_attr(name: str) -> Callable[[dict], dict]:
    return lambda data: {"time": _iso((data.get("times") or {}).get(name))}


def _gust_attrs(data: dict) -> dict:
    d = ((data.get("values") or {}).get("gustDirection") or {}).get("value")
    return {"direction": wind_dir(d)[0], "time": _iso((data.get("times") or {}).get("gust"))}


def _wind_dir_attrs(data: dict) -> dict:
    d = ((data.get("values") or {}).get("windDirection") or {}).get("value")
    return {"degrees": wind_dir(d)[1]}


def _weather_attrs(data: dict) -> dict:
    return {"code": ((data.get("values") or {}).get("weather") or {}).get("value")}


def _pressure_attrs(data: dict) -> dict:
    return {"station_pressure": ((data.get("values") or {}).get("pressure") or {}).get("value")}


_C = UnitOfTemperature.CELSIUS
_MM = UnitOfPrecipitationDepth.MILLIMETERS
_MS = UnitOfSpeed.METERS_PER_SECOND
_SD = SensorDeviceClass

AMEDAS_SENSORS: list[JmaAmedasDescription] = [
    _num("temp", "気温", "temp", _C, _SD.TEMPERATURE, True),
    _num("humidity", "湿度", "humidity", PERCENTAGE, _SD.HUMIDITY, True),
    _num("precip_10m", "降水量 10 分", "precipitation10m", _MM, _SD.PRECIPITATION, True, None),
    _num("precip_1h", "降水量 1 時間", "precipitation1h", _MM, _SD.PRECIPITATION, True, None),
    _num("precip_3h", "降水量 3 時間", "precipitation3h", _MM, _SD.PRECIPITATION, False, None),
    _num("precip_24h", "降水量 24 時間", "precipitation24h", _MM, _SD.PRECIPITATION, False, None),
    _num("wind_speed", "風速", "wind", _MS, _SD.WIND_SPEED, True),
    JmaAmedasDescription(
        key="wind_direction", name="風向", source="windDirection", icon="mdi:compass-outline",
        entity_registry_enabled_default=False,
        value_fn=lambda v: wind_dir(v)[0], attrs_fn=_wind_dir_attrs,
    ),
    _num("gust", "最大瞬間風速 今日", "gust", _MS, _SD.WIND_SPEED, False, None, _gust_attrs),
    _num("temp_max_today", "最高気温 今日", "maxTemp", _C, _SD.TEMPERATURE, True, None,
         _time_attr("maxTemp")),
    _num("temp_min_today", "最低気温 今日", "minTemp", _C, _SD.TEMPERATURE, True, None,
         _time_attr("minTemp")),
    _num("sun_10m", "日照 10 分", "sun10m", UnitOfTime.MINUTES, _SD.DURATION, False, None),
    _num("sun_1h", "日照 1 時間", "sun1h", UnitOfTime.HOURS, _SD.DURATION, False, None),
    _num("pressure", "気圧", "normalPressure", UnitOfPressure.HPA, _SD.ATMOSPHERIC_PRESSURE, False,
         attrs_fn=_pressure_attrs),
    _num("visibility", "視程", "visibility", UnitOfLength.METERS, _SD.DISTANCE, False),
    _num("snow_depth", "積雪深", "snow", UnitOfLength.CENTIMETERS, _SD.DISTANCE, False),
    JmaAmedasDescription(
        key="weather", name="観測の天気", source="weather", icon="mdi:weather-partly-snowy-rainy",
        entity_registry_enabled_default=False,
        value_fn=weather_name, attrs_fn=_weather_attrs,
    ),
    JmaAmedasDescription(
        key="observed_at", name="観測時刻", source="", device_class=_SD.TIMESTAMP,
        entity_registry_enabled_default=False,
    ),
]


class JmaAmedasSensor(CoordinatorEntity, SensorEntity):
    """アメダスの値 1 つ。出どころが無ければ unknown。"""

    _attr_has_entity_name = True
    _attr_attribution = "気象庁"
    entity_description: JmaAmedasDescription

    def __init__(self, entry, description: JmaAmedasDescription) -> None:
        super().__init__(entry.runtime_data.amedas)
        self.entity_description = description
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_am_{description.key}"
        self.entity_id = f"sensor.{DOMAIN}_{class20}_am_{description.key}"
        self._attr_device_info = jma_device_info(entry)

    def _data(self) -> dict:
        return self.coordinator.data or {}

    def _item(self) -> dict | None:
        src = self.entity_description.source
        return (self._data().get("values") or {}).get(src) if src else None

    @property
    def native_value(self) -> Any:
        desc = self.entity_description
        if desc.key == "observed_at":
            return self._data().get("observed_at")
        item = self._item()
        if item is None:
            return None
        v = item["value"]
        return desc.value_fn(v) if desc.value_fn else v

    @property
    def extra_state_attributes(self) -> dict | None:
        data = self._data()
        item = self._item()
        if self.entity_description.key == "observed_at":
            st = data.get("station") or {}
            attrs = {"station_code": st.get("code"), "station_name": st.get("name")}
        elif item is None:
            attrs = {}
        else:
            attrs = {
                "station_code": item["station_code"],
                "station_name": item["station_name"],
                "observed_at": _iso(item["observed_at"]),
            }
            if item.get("distance_km") is not None:
                attrs["distance_km"] = item["distance_km"]
            if item.get("quality") is not None:
                attrs["quality"] = item["quality"]
        fn = self.entity_description.attrs_fn
        if fn is not None and item is not None:
            attrs.update(fn(data))
        return attrs or None


class JmaRainBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """雨（直近 1 時間か 10 分に降水があれば on）。"""

    _attr_has_entity_name = True
    _attr_attribution = "気象庁"
    _attr_name = "雨"
    _attr_device_class = BinarySensorDeviceClass.MOISTURE

    def __init__(self, entry) -> None:
        super().__init__(entry.runtime_data.amedas)
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_am_rain"
        self.entity_id = f"binary_sensor.{DOMAIN}_{class20}_am_rain"
        self._attr_device_info = jma_device_info(entry)

    @property
    def is_on(self) -> bool | None:
        return (self.coordinator.data or {}).get("raining")

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data or {}
        values = data.get("values") or {}
        st = data.get("rain_station") or {}
        return {
            "station_code": st.get("code"),
            "station_name": st.get("name"),
            "precipitation10m": (values.get("precipitation10m") or {}).get("value"),
            "precipitation1h": (values.get("precipitation1h") or {}).get("value"),
        }
