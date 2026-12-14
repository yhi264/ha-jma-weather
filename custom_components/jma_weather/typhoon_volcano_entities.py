"""台風・火山のセンサーと binary_sensor（地点ごと）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfLength
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CLASS20, DOMAIN
from .device import jma_device_info

# key -> (name, icon, data key)
TYPHOON_PROB_SENSORS: dict[str, tuple[str, str, str]] = {
    "typhoon_prob_24h": ("台風の暴風域に入る確率（24時間）", "mdi:weather-hurricane", "prob_24h"),
    "typhoon_prob_5d": ("台風の暴風域に入る確率（5日）", "mdi:weather-hurricane-outline", "prob_5d"),
}


class _Base(CoordinatorEntity):
    _attr_has_entity_name = True
    _attr_attribution = "気象庁"

    def __init__(self, entry, coordinator, platform: str, key: str, name: str, icon: str) -> None:
        super().__init__(coordinator)
        class20 = entry.data[CONF_CLASS20]
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self.entity_id = f"{platform}.{DOMAIN}_{class20}_{key}"
        self._attr_device_info = jma_device_info(entry)

    @property
    def _d(self) -> dict:
        return self.coordinator.data or {}


class JmaTyphoonProbSensor(_Base, SensorEntity):
    """地点の区域が台風の暴風域に入る確率（台風ごとの最大）。"""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry, key: str) -> None:
        name, icon, self._data_key = TYPHOON_PROB_SENSORS[key]
        super().__init__(entry, entry.runtime_data.typhoon, "sensor", key, name, icon)

    @property
    def native_value(self) -> int | None:
        return self._d.get(self._data_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        by = self._d.get("prob_by_typhoon") or {}
        return {"report_datetime": self._d.get("prob_report_datetime"), "by_typhoon": by}


def _tc_summary(tc: dict) -> dict[str, Any]:
    storm = tc.get("storm") or []
    return {
        "event_id": tc.get("event_id"), "number": tc.get("number"), "name": tc.get("name"),
        "name_kana": tc.get("name_kana"), "class": tc.get("typhoon_class"),
        "pressure": tc.get("pressure"), "max_wind": tc.get("max_wind"), "location": tc.get("location"),
        "storm_radius_km": max((a["radius_km"] for a in storm), default=None),
        "distance_km": tc.get("distance_km"), "report_datetime": tc.get("report_datetime"),
    }


class JmaTyphoonDistanceSensor(_Base, SensorEntity):
    """最も近い台風の中心までの距離。台風が無い・位置が取れないときは unknown。"""

    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.typhoon, "sensor", "typhoon_distance",
                         "最も近い台風", "mdi:map-marker-distance")

    @property
    def native_value(self) -> float | None:
        n = self._d.get("nearest")
        return None if n is None else n.get("distance_km")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        n = self._d.get("nearest")
        attrs = _tc_summary(n) if n else {}
        attrs.pop("distance_km", None)
        others = [t for t in self._d.get("typhoons") or [] if n is None or t["event_id"] != n["event_id"]]
        attrs["others"] = [_tc_summary(t) for t in others]
        return attrs


class JmaTyphoonStormBinarySensor(_Base, BinarySensorEntity):
    """地点が、いずれかの台風の実況の暴風域の中。位置が取れなければ unknown。"""

    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.typhoon, "binary_sensor", "typhoon_storm",
                         "台風の暴風域", "mdi:weather-hurricane")

    @property
    def is_on(self) -> bool | None:
        return self._d.get("in_storm")


class JmaVolcanoLevelSensor(_Base, SensorEntity):
    """市町村が対象の火山と近くの火山の、噴火警戒レベルの最大（無ければ 0）。"""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.volcano, "sensor", "volcano_level",
                         "噴火警戒レベル", "mdi:volcano")

    @property
    def native_value(self) -> int | None:
        return self._d.get("level")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"volcanoes": self._d.get("volcanoes") or [], "report_datetime": self._d.get("report_datetime")}


class JmaAshfallBinarySensor(_Base, BinarySensorEntity):
    """やや多量以上の降灰予報（時間内）か、火山灰警報・注意報が市町村に出ている。"""

    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.volcano, "binary_sensor", "ashfall", "降灰", "mdi:volcano-outline")

    @property
    def is_on(self) -> bool | None:
        return self._d.get("ashfall")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        a = self._d.get("ash") or {}
        until = a.get("until")
        return {"amount": a.get("amount"), "volcano": a.get("volcano"),
                "until": until.isoformat() if until else None, "source": a.get("source")}


class JmaVolcanoWatchedSensor(_Base, SensorEntity):
    """見ている火山の名前（自動: 市町村が対象の火山と近くの火山。選んだときは対象の火山と選んだ火山）。"""

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.volcano, "sensor", "volcano_watched",
                         "見張る火山", "mdi:image-filter-hdr")

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.data:
            return None
        from .kozui_entities import join_names
        return join_names([v.get("name") or v.get("code", "") for v in self._d.get("volcanoes") or []])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "mode": self._d.get("mode", "auto"),
            "volcanoes": [{k: v.get(k) for k in ("name", "code", "relation", "distance_km")}
                          for v in self._d.get("volcanoes") or []],
        }
