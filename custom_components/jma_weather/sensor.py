"""集約 sensor: 発表中の警報件数 + 詳細属性（共有コーディネーター参照）。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import datetime as dt
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import JmaConfigEntry
from .amedas_entities import AMEDAS_SENSORS, JmaAmedasSensor
from .const import CONF_AREA_NAME, CONF_CLASS20, DOMAIN
from .device import jma_device_info
from .forecast_parse import day_for, pop_now
from .kikikuru_entities import KIKIKURU_SENSORS, JmaKikikuruSensor
from .nowcast_entities import NOWCAST_SENSORS, JmaNowcastSensor
from .text_entities import TEXT_SENSORS, JmaTextSensor
from .kozui_entities import JmaKozuiLevelSensor, JmaKozuiWatchedSensor
from .typhoon_volcano_entities import (
    TYPHOON_PROB_SENSORS, JmaTyphoonDistanceSensor, JmaTyphoonProbSensor, JmaVolcanoLevelSensor,
    JmaVolcanoWatchedSensor,
)

_EMPTY = {"count": 0, "summary": "なし", "warnings": [],
          "has_special_warning": False, "max_level": None, "report_datetime": ""}


async def async_setup_entry(
    hass: HomeAssistant, entry: JmaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    on = entry.runtime_data.features
    entities: list[SensorEntity] = [JmaWarningCountSensor(entry)]
    if "forecast" in on:
        entities += [JmaForecastSensor(entry, d) for d in FORECAST_SENSORS]
    if "amedas" in on:
        entities += [JmaAmedasSensor(entry, d) for d in AMEDAS_SENSORS]
    if "nowcast" in on:
        entities += [JmaNowcastSensor(entry, d) for d in NOWCAST_SENSORS]
    if "kikikuru" in on:
        entities += [JmaKikikuruSensor(entry, k) for k in KIKIKURU_SENSORS]
    if "text" in on:
        entities += [JmaTextSensor(entry, k) for k in TEXT_SENSORS]
    if "typhoon" in on:
        entities += [JmaTyphoonProbSensor(entry, k) for k in TYPHOON_PROB_SENSORS]
        entities.append(JmaTyphoonDistanceSensor(entry))
    if "volcano" in on:
        entities += [JmaVolcanoLevelSensor(entry), JmaVolcanoWatchedSensor(entry)]
    if "kozui" in on:
        entities += [JmaKozuiLevelSensor(entry), JmaKozuiWatchedSensor(entry)]
    entry.runtime_data.unique_ids.update(e.unique_id for e in entities)
    async_add_entities(entities)
    entry.runtime_data.platforms_ready.add("sensor")


class JmaWarningCountSensor(CoordinatorEntity, SensorEntity):
    """発表中の警報・注意報件数。"""

    _attr_has_entity_name = True
    _attr_name = "警報注意報"
    _attr_icon = "mdi:weather-lightning-rainy"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: JmaConfigEntry) -> None:
        super().__init__(entry.runtime_data.warning)
        self._class20 = entry.data[CONF_CLASS20]
        self._area_name = entry.data[CONF_AREA_NAME]
        self._attr_unique_id = f"{entry.entry_id}_warnings"
        self.entity_id = f"sensor.{DOMAIN}_{self._class20}_warnings"
        self._attr_device_info = jma_device_info(entry)

    def _data(self) -> dict:
        return (self.coordinator.data or {}).get(self._class20) or _EMPTY

    @property
    def native_value(self) -> int:
        return self._data()["count"]

    @property
    def extra_state_attributes(self) -> dict:
        d = self._data()
        return {
            "summary": d["summary"],
            "warnings": d["warnings"],
            "has_special_warning": d["has_special_warning"],
            "max_level": d["max_level"],
            "report_datetime": d["report_datetime"],
            "area_name": self._area_name,
        }


# ---- B: 天気予報のセンサー ----


@dataclass(frozen=True, kw_only=True)
class JmaForecastDescription(SensorEntityDescription):
    """予報のセンサー。value_fn(data, now) が値、attrs_fn(data, now) が属性を返す。"""

    value_fn: Callable[[dict, dt.datetime], Any]
    attrs_fn: Callable[[dict, dt.datetime], dict] | None = None


def _day(data: dict, now: dt.datetime, offset: int) -> dict:
    days = (data.get("forecast") or {}).get("days") or []
    return day_for(days, now.date(), offset) or {}


def _weather_attrs(offset: int) -> Callable[[dict, dt.datetime], dict]:
    def fn(data: dict, now: dt.datetime) -> dict:
        d = _day(data, now, offset)
        return {"date": d.get("date"), "weather_code": d.get("weather_code"),
                "condition": d.get("condition")}
    return fn


def _field(offset: int, key: str) -> Callable[[dict, dt.datetime], Any]:
    return lambda data, now: _day(data, now, offset).get(key)


def _weather(key: str, name: str, offset: int, enabled: bool) -> JmaForecastDescription:
    return JmaForecastDescription(
        key=key, name=name, icon="mdi:weather-partly-cloudy",
        entity_registry_enabled_default=enabled,
        value_fn=lambda data, now: _day(data, now, offset).get("weather_text")
        or _day(data, now, offset).get("weather_code"),
        attrs_fn=_weather_attrs(offset),
    )


def _pop(key: str, name: str, offset: int, enabled: bool) -> JmaForecastDescription:
    return JmaForecastDescription(
        key=key, name=name, icon="mdi:umbrella-outline",
        native_unit_of_measurement=PERCENTAGE,
        entity_registry_enabled_default=enabled,
        value_fn=_field(offset, "pop_max"),
    )


def _temp(key: str, name: str, offset: int, field: str, enabled: bool) -> JmaForecastDescription:
    return JmaForecastDescription(
        key=key, name=name, device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_registry_enabled_default=enabled,
        value_fn=_field(offset, field),
    )


def _text(key: str, name: str, offset: int, field: str, icon: str) -> JmaForecastDescription:
    return JmaForecastDescription(
        key=key, name=name, icon=icon, entity_registry_enabled_default=False,
        value_fn=_field(offset, field),
    )


def _overview_value(data: dict, now: dt.datetime) -> str | None:
    ov = data.get("overview") or {}
    s = ov.get("headline") or ov.get("text") or ""
    return s.strip()[:255] or None


def _report_dt(data: dict, now: dt.datetime) -> dt.datetime | None:
    rdt = (data.get("forecast") or {}).get("report_datetime") or ""
    try:
        return dt.datetime.fromisoformat(rdt)
    except ValueError:
        return None


FORECAST_SENSORS: list[JmaForecastDescription] = [
    _weather("weather_today", "天気 今日", 0, True),
    _weather("weather_tomorrow", "天気 明日", 1, True),
    _weather("weather_day2", "天気 明後日", 2, False),
    _pop("pop_today_max", "降水確率 今日の最大", 0, True),
    _pop("pop_tomorrow_max", "降水確率 明日の最大", 1, True),
    JmaForecastDescription(
        key="pop_now", name="降水確率 いまの 6 時間", icon="mdi:umbrella-outline",
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data, now: pop_now((data.get("forecast") or {}).get("pop_slots") or [], now),
        attrs_fn=lambda data, now: {"slots": (data.get("forecast") or {}).get("pop_slots") or []},
    ),
    _temp("temp_max_today", "最高気温 今日", 0, "temp_max", True),
    _temp("temp_max_tomorrow", "最高気温 明日", 1, "temp_max", True),
    _temp("temp_min_tomorrow", "最低気温 明日", 1, "temp_min", True),
    _text("wind_today", "風 今日", 0, "wind", "mdi:weather-windy"),
    _text("wind_tomorrow", "風 明日", 1, "wind", "mdi:weather-windy"),
    _text("wave_today", "波 今日", 0, "wave", "mdi:waves"),
    _text("wave_tomorrow", "波 明日", 1, "wave", "mdi:waves"),
    JmaForecastDescription(
        key="overview", name="天気概況", icon="mdi:text-box-outline",
        entity_registry_enabled_default=False,
        value_fn=_overview_value,
        attrs_fn=lambda data, now: {
            "headline": (data.get("overview") or {}).get("headline"),
            "text": (data.get("overview") or {}).get("text"),
            "report_datetime": (data.get("overview") or {}).get("report_datetime"),
        },
    ),
    JmaForecastDescription(
        key="report_datetime", name="予報の発表時刻", device_class=SensorDeviceClass.TIMESTAMP,
        entity_registry_enabled_default=False, value_fn=_report_dt,
    ),
]
for _n in range(3, 7):
    FORECAST_SENSORS += [
        _weather(f"week_d{_n}_weather", f"天気 {_n} 日後", _n, False),
        _pop(f"week_d{_n}_pop", f"降水確率 {_n} 日後", _n, False),
        _temp(f"week_d{_n}_temp_max", f"最高気温 {_n} 日後", _n, "temp_max", False),
        _temp(f"week_d{_n}_temp_min", f"最低気温 {_n} 日後", _n, "temp_min", False),
        _text(f"week_d{_n}_reliability", f"信頼度 {_n} 日後", _n, "reliability", "mdi:check-decagram-outline"),
    ]


class JmaForecastSensor(CoordinatorEntity, SensorEntity):
    """予報の値 1 つ。「今日」は日本時間の暦の日付で決める。"""

    _attr_has_entity_name = True
    entity_description: JmaForecastDescription

    def __init__(self, entry: JmaConfigEntry, description: JmaForecastDescription) -> None:
        super().__init__(entry.runtime_data.forecast)
        self.entity_description = description
        class20 = entry.data[CONF_CLASS20]
        self._attr_unique_id = f"{entry.entry_id}_fc_{description.key}"
        self.entity_id = f"sensor.{DOMAIN}_{class20}_fc_{description.key}"
        self._attr_device_info = jma_device_info(entry)

    def _data(self) -> dict:
        return self.coordinator.data or {}

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self._data(), self.coordinator._now())

    @property
    def extra_state_attributes(self) -> dict | None:
        fn = self.entity_description.attrs_fn
        return fn(self._data(), self.coordinator._now()) if fn else None
