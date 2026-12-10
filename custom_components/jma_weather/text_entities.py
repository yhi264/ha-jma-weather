"""文章の気象情報のセンサー（府県・地方）と線状降水帯の binary_sensor（地点ごと）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CLASS20, DOMAIN
from .device import jma_device_info

# key -> (name, icon)
TEXT_SENSORS: dict[str, tuple[str, str]] = {
    "pref": ("府県気象解説情報", "mdi:text-box-outline"),
    "region": ("地方気象解説情報", "mdi:text-box-multiple-outline"),
}
_ATTRS = ("headline", "tags", "areas", "report_datetime", "info_type", "serial", "event_id",
          "summary", "advice", "notes", "last_issue")
NONE_STATE = "なし"
MAX_STATE = 255


class JmaTextSensor(CoordinatorEntity, SensorEntity):
    """最新の気象解説情報の表題。発表から 24 時間を過ぎたら「なし」。"""

    _attr_has_entity_name = True
    _attr_attribution = "気象庁"

    def __init__(self, entry, key: str) -> None:
        super().__init__(entry.runtime_data.text)
        self._key = key
        name, icon = TEXT_SENSORS[key]
        class20 = entry.data[CONF_CLASS20]
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_info_{key}"
        self.entity_id = f"sensor.{DOMAIN}_{class20}_info_{key}"
        self._attr_device_info = jma_device_info(entry)

    def _info(self) -> dict | None:
        return (self.coordinator.data or {}).get(self._key)

    @property
    def native_value(self) -> str:
        info = self._info()
        if not info:
            return NONE_STATE
        return (info.get("title") or NONE_STATE)[:MAX_STATE]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        info = self._info() or {}
        return {k: info.get(k) for k in _ATTRS}


class JmaSenjoBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """線状降水帯（府県気象防災速報）が地点の一次細分区域に出ていて有効な間 on。"""

    _attr_has_entity_name = True
    _attr_attribution = "気象庁"
    _attr_name = "線状降水帯"
    _attr_device_class = BinarySensorDeviceClass.SAFETY
    _attr_icon = "mdi:weather-pouring"

    def __init__(self, entry) -> None:
        super().__init__(entry.runtime_data.text)
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_senjo"
        self.entity_id = f"binary_sensor.{DOMAIN}_{class20}_senjo"
        self._attr_device_info = jma_device_info(entry)

    def _s(self) -> dict:
        return (self.coordinator.data or {}).get("senjo") or {}

    @property
    def is_on(self) -> bool:
        return bool(self._s().get("active"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._s()
        until = s.get("until")
        return {"headline": s.get("headline"), "report_datetime": s.get("report_datetime"),
                "kind": s.get("kind"), "until": until.isoformat() if until else None}
