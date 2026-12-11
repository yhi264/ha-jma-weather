"""指定河川洪水予報のセンサー（地点ごと）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity

from .typhoon_volcano_entities import _Base


class JmaKozuiLevelSensor(_Base, SensorEntity):
    """対象の川の指定河川洪水予報の段階の最大（0 なし、2〜5）。取れないときは unknown。"""

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.kozui, "sensor", "kozui_level",
                         "指定河川洪水予報", "mdi:waves-arrow-up")

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.last_update_success or not self.coordinator.data:
            return None
        return self._d.get("level")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "rivers": self._d.get("rivers", []),
            "mode": self._d.get("mode"),
            "watched": self._d.get("watched", []),
        }
