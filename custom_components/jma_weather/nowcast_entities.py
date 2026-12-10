"""ナウキャストのセンサーと 1 時間以内の雨の binary_sensor（地点ごと）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime, UnitOfVolumetricFlux
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CLASS20, DOMAIN
from .device import jma_device_info


@dataclass(frozen=True, kw_only=True)
class JmaNowcastDescription(SensorEntityDescription):
    """element: data のキー（rain・thunder・tornado）。field: その中の値（now・max・start_in）。"""

    element: str
    field: str


_MMH = UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR
_M = SensorStateClass.MEASUREMENT

NOWCAST_SENSORS: list[JmaNowcastDescription] = [
    JmaNowcastDescription(
        key="rain_now", name="雨の強さ いま", element="rain", field="now",
        native_unit_of_measurement=_MMH, suggested_unit_of_measurement=_MMH,
        device_class=SensorDeviceClass.PRECIPITATION_INTENSITY, state_class=_M,
    ),
    JmaNowcastDescription(
        key="rain_max_1h", name="雨の強さ 1 時間以内の最大", element="rain", field="max",
        native_unit_of_measurement=_MMH, suggested_unit_of_measurement=_MMH,
        device_class=SensorDeviceClass.PRECIPITATION_INTENSITY,
    ),
    JmaNowcastDescription(
        key="rain_start_in", name="降り出しまで", element="rain", field="start_in",
        native_unit_of_measurement=UnitOfTime.MINUTES, device_class=SensorDeviceClass.DURATION,
        icon="mdi:weather-rainy",
    ),
    JmaNowcastDescription(
        key="thunder_now", name="雷の活動度 いま", element="thunder", field="now",
        state_class=_M, icon="mdi:weather-lightning",
    ),
    JmaNowcastDescription(
        key="thunder_max_1h", name="雷の活動度 1 時間以内の最大", element="thunder", field="max",
        icon="mdi:weather-lightning",
    ),
    JmaNowcastDescription(
        key="tornado_now", name="竜巻の発生確度 いま", element="tornado", field="now",
        state_class=_M, icon="mdi:weather-tornado", entity_registry_enabled_default=False,
    ),
    JmaNowcastDescription(
        key="tornado_max_1h", name="竜巻の発生確度 1 時間以内の最大", element="tornado",
        field="max", icon="mdi:weather-tornado",
    ),
]


def _iso(t) -> str | None:
    return t.isoformat() if t is not None else None


class _NowcastBase(CoordinatorEntity):
    _attr_has_entity_name = True
    _attr_attribution = "気象庁"

    def _element(self, name: str) -> dict | None:
        el = (self.coordinator.data or {}).get(name)
        if not el or el.get("missing"):
            return None
        return el

    def _common_attrs(self, name: str) -> dict:
        data = self.coordinator.data or {}
        el = data.get(name) or {}
        return {"basetime": _iso(el.get("basetime")), "location_source": data.get("location_source")}


class JmaNowcastSensor(_NowcastBase, SensorEntity):
    """ナウキャストの値 1 つ。欠け・古いときは unknown。"""

    entity_description: JmaNowcastDescription

    def __init__(self, entry, description: JmaNowcastDescription) -> None:
        super().__init__(entry.runtime_data.nowcast)
        self.entity_description = description
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_nc_{description.key}"
        self.entity_id = f"sensor.{DOMAIN}_{class20}_nc_{description.key}"
        self._attr_device_info = jma_device_info(entry)

    @property
    def native_value(self) -> Any:
        desc = self.entity_description
        el = self._element(desc.element)
        if el is None:
            return None
        v = el.get(desc.field)
        if desc.element == "rain" and isinstance(v, tuple):
            return v[0]
        return v

    @property
    def extra_state_attributes(self) -> dict:
        desc = self.entity_description
        attrs = self._common_attrs(desc.element)
        el = self._element(desc.element)
        if el is not None:
            v = el.get(desc.field)
            if desc.element == "rain" and isinstance(v, tuple):
                attrs["range"] = v[1]
            if desc.field == "max":
                attrs["at"] = _iso(el.get("max_at"))
        return attrs


class JmaNowcastRainBinarySensor(_NowcastBase, BinarySensorEntity):
    """1 時間以内の雨（いま、または予測にしきい値以上の雨）。"""

    _attr_name = "1 時間以内の雨"
    _attr_device_class = BinarySensorDeviceClass.MOISTURE

    def __init__(self, entry) -> None:
        super().__init__(entry.runtime_data.nowcast)
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_nc_rain_1h"
        self.entity_id = f"binary_sensor.{DOMAIN}_{class20}_nc_rain_1h"
        self._attr_device_info = jma_device_info(entry)

    @property
    def is_on(self) -> bool | None:
        el = self._element("rain")
        return None if el is None else el.get("any")

    @property
    def extra_state_attributes(self) -> dict:
        attrs = self._common_attrs("rain")
        el = self._element("rain")
        attrs["start_in"] = None if el is None else el.get("start_in")
        return attrs
