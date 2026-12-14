"""キキクルのセンサーと警戒以上の binary_sensor（地点ごと）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CLASS20, DOMAIN
from .device import jma_device_info
from .kikikuru_parse import KIKIKURU_LABELS, RIVER_LABELS

# key -> (name, icon)
KIKIKURU_SENSORS: dict[str, tuple[str, str]] = {
    "land": ("土砂キキクル", "mdi:landslide"),
    "inund": ("浸水キキクル", "mdi:home-flood"),
    "flood": ("洪水キキクル 近くの川", "mdi:waves-arrow-up"),
    "river": ("指定河川洪水予報 近くの区間", "mdi:waves"),
}
# element -> level at or above which it counts as 警戒 (alert level 3)
ALERT_FROM = {"land": 2, "inund": 2, "flood": 2, "river": 3}


def _alert_level(key: str, level: int | None) -> int | None:
    if not level:
        return None
    if key == "river":
        return level if level >= 2 else None  # level 1 is below 氾濫注意
    return level + 1


class _KikikuruBase(CoordinatorEntity):
    _attr_has_entity_name = True
    _attr_attribution = "気象庁"

    def _common_attrs(self) -> dict:
        data = self.coordinator.data or {}
        bt = data.get("basetime")
        return {"basetime": bt.isoformat() if bt else None,
                "location_source": data.get("location_source")}

    def _level(self, key: str) -> int | None:
        return ((self.coordinator.data or {}).get(key) or {}).get("level")


class JmaKikikuruSensor(_KikikuruBase, SensorEntity):
    """キキクル 1 要素の段階（整数）。取れないときは unknown。"""

    def __init__(self, entry, key: str) -> None:
        super().__init__(entry.runtime_data.kikikuru)
        self._key = key
        name, icon = KIKIKURU_SENSORS[key]
        class20 = entry.data[CONF_CLASS20]
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_ks_{key}"
        self.entity_id = f"sensor.{DOMAIN}_{class20}_ks_{key}"
        self._attr_device_info = jma_device_info(entry)

    @property
    def native_value(self) -> int | None:
        return self._level(self._key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        level = self._level(self._key)
        labels = RIVER_LABELS if self._key == "river" else KIKIKURU_LABELS
        attrs = self._common_attrs()
        attrs["label"] = None if level is None else labels.get(level, str(level))
        al = _alert_level(self._key, level)
        if al is not None:
            attrs["alert_level"] = al
        if self._key in ("flood", "river"):
            attrs["radius_km"] = self.coordinator.radius_km
        if self._key == "river":
            attrs["areas"] = list(((self.coordinator.data or {}).get("river") or {}).get("areas") or [])
        return attrs


class JmaKikikuruAlertBinarySensor(_KikikuruBase, BinarySensorEntity):
    """どれかが警戒（警戒レベル 3 相当）以上。取れない要素があり、ほかが警戒未満なら unknown。"""

    _attr_name = "キキクル 警戒以上"
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, entry) -> None:
        super().__init__(entry.runtime_data.kikikuru)
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_ks_alert"
        self.entity_id = f"binary_sensor.{DOMAIN}_{class20}_ks_alert"
        self._attr_device_info = jma_device_info(entry)

    def _hits(self) -> list[str]:
        return [k for k, lim in ALERT_FROM.items()
                if (lv := self._level(k)) is not None and lv >= lim]

    @property
    def is_on(self) -> bool | None:
        if self._hits():
            return True
        if any(self._level(k) is None for k in ALERT_FROM):
            return None
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = self._common_attrs()
        attrs["elements"] = self._hits()
        return attrs
