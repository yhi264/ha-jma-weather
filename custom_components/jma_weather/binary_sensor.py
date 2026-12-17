"""現象ごと binary_sensor（雷/大雨/…）。on = 該当現象が発表/継続中。"""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass, BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import JmaConfigEntry
from .amedas_entities import JmaRainBinarySensor
from .const import CONF_CLASS20, DOMAIN, LEVEL_SPECIAL, PHENOMENA, kind_of, phenomenon_of
from .device import jma_device_info
from .kikikuru_entities import JmaKikikuruAlertBinarySensor
from .nowcast_entities import JmaNowcastRainBinarySensor
from .text_entities import JmaSenjoBinarySensor
from .typhoon_volcano_entities import JmaAshfallBinarySensor, JmaTyphoonStormBinarySensor

_LEVEL_RANK = {"特別警報": 3, "警報": 2, "注意報": 1}


# 防災情報の定義: (group, 表示名, coordinator data キー)。土砂災害警戒情報は 0.12.0 で外した（警報の dosha と重なる）
_BOSAI_SENSORS = [
    ("tatsumaki", "竜巻注意情報", "tatsumaki"),
    ("kirokuame", "記録的短時間大雨情報", "kirokuame"),
]


async def async_setup_entry(
    hass: HomeAssistant, entry: JmaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list = [
        (JmaKozuiPhenomenonBinarySensor if p["group"] == "kozui" else JmaPhenomenonBinarySensor)(entry, p)
        for p in PHENOMENA
    ]
    entities += [JmaBosaiBinarySensor(entry, *cfg) for cfg in _BOSAI_SENSORS]
    on = entry.runtime_data.features
    for key, cls in (("amedas", JmaRainBinarySensor), ("nowcast", JmaNowcastRainBinarySensor),
                     ("kikikuru", JmaKikikuruAlertBinarySensor), ("text", JmaSenjoBinarySensor),
                     ("typhoon", JmaTyphoonStormBinarySensor), ("volcano", JmaAshfallBinarySensor)):
        if key in on:
            entities.append(cls(entry))
    entry.runtime_data.unique_ids.update(e.unique_id for e in entities)
    async_add_entities(entities)
    entry.runtime_data.platforms_ready.add("binary_sensor")


class JmaPhenomenonBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """1 現象 = 1 binary_sensor（共有警報コーディネーター参照）。"""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, entry: JmaConfigEntry, phenomenon: dict) -> None:
        super().__init__(entry.runtime_data.warning)
        self._codes = set(phenomenon["codes"])
        group = phenomenon["group"]
        self._group = group
        self._class20 = entry.data[CONF_CLASS20]
        self._attr_name = phenomenon["name"]
        self._attr_unique_id = f"{entry.entry_id}_{group}"
        self.entity_id = f"binary_sensor.{DOMAIN}_{self._class20}_{group}"
        self._attr_entity_registry_enabled_default = phenomenon["enabled_default"]
        self._attr_device_info = jma_device_info(entry)

    def _active(self) -> list[dict]:
        d = (self.coordinator.data or {}).get(self._class20) or {"warnings": []}
        if self._group == "tokubetsu":
            return [w for w in d["warnings"] if kind_of(w["code"], w.get("name", "")) == LEVEL_SPECIAL]
        return [w for w in d["warnings"]
                if w["code"] in self._codes or phenomenon_of(w["code"], w.get("name", "")) == self._group]

    @property
    def is_on(self) -> bool:
        return bool(self._active())

    @property
    def extra_state_attributes(self) -> dict:
        active = self._active()
        if not active:
            return {"level": None, "status": "なし"}
        top = max(
            active,
            key=lambda w: ((w["level"] or 0), _LEVEL_RANK.get(kind_of(w["code"], w.get("name", "")), 0)),
        )
        return {"level": top["level"], "status": top["status"]}


class JmaKozuiPhenomenonBinarySensor(JmaPhenomenonBinarySensor):
    """洪水: 既存の警報のコード（旧形式）か、指定河川洪水予報の対象の川のどれかがレベル２以上で on。"""

    def __init__(self, entry: JmaConfigEntry, phenomenon: dict) -> None:
        super().__init__(entry, phenomenon)
        self._kozui = entry.runtime_data.kozui

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._kozui is not None:
            self.async_on_remove(self._kozui.async_add_listener(self.async_write_ha_state))

    def _rivers(self) -> list[dict]:
        # the last good state is kept through a failed fetch (rivers age out after 48 h)
        if self._kozui is None:  # designated river forecasts are not watched here
            return []
        return (self._kozui.data or {}).get("rivers", [])

    @property
    def is_on(self) -> bool:
        return super().is_on or bool(self._rivers())

    @property
    def extra_state_attributes(self) -> dict:
        attrs = {**super().extra_state_attributes, "rivers": self._rivers()}
        rivers = self._rivers()
        # rivers are sorted by level; a river above the warning (or alone) sets level/status, a tie keeps the warning
        if rivers and rivers[0]["level"] > (attrs["level"] or 0):
            attrs["level"] = rivers[0]["level"]
            attrs["status"] = rivers[0]["kind"]
        return attrs


class JmaBosaiBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """防災情報1種 = 1 binary_sensor（bosai coordinator 参照）。"""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, entry: JmaConfigEntry, group: str, name: str, key: str) -> None:
        super().__init__(entry.runtime_data.bosai)
        self._key = key
        class20 = entry.data[CONF_CLASS20]
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{group}"
        self.entity_id = f"binary_sensor.{DOMAIN}_{class20}_{group}"
        self._attr_device_info = jma_device_info(entry)

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data[self._key]["active"])

    @property
    def extra_state_attributes(self) -> dict:
        d = self.coordinator.data[self._key]
        attrs = {
            "info_type": d.get("info_type", ""),
            "report_datetime": d.get("report_datetime", ""),
            "headline": d.get("headline", ""),
        }
        if "valid_until" in d:
            attrs["valid_until"] = d["valid_until"]
        if "target_areas" in d:
            attrs["target_areas"] = d["target_areas"]
        return attrs
