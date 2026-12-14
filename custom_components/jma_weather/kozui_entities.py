"""指定河川洪水予報のセンサー（地点ごと）。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity

from .const import CONF_KOZUI_RIVERS, CONF_OFFICE
from .kozui_parse import load_rivers, prefecture_name, watched_rivers_text
from .typhoon_volcano_entities import _Base

MAX_STATE = 255


def join_names(names: list[str]) -> str:
    """名前を「、」でつなぐ。状態の上限を超えるなら、入る分だけ並べて「ほか N」。空なら「なし」。"""
    if not names:
        return "なし"
    text = "、".join(names)
    if len(text) <= MAX_STATE:
        return text
    for k in range(len(names) - 1, 0, -1):
        text = "、".join(names[:k]) + f" ほか{len(names) - k}"
        if len(text) <= MAX_STATE:
            return text
    return names[0][:MAX_STATE - 8] + f" ほか{len(names) - 1}"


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


class JmaKozuiWatchedSensor(_Base, SensorEntity):
    """見張っている指定河川の名前（オプションで選んだ川。空なら府県の指定河川すべて）。"""

    def __init__(self, entry) -> None:
        super().__init__(entry, entry.runtime_data.kozui, "sensor", "kozui_watched",
                         "見張る川", "mdi:waves")
        self._codes = list(entry.options.get(CONF_KOZUI_RIVERS, []))
        self._office = entry.data.get(CONF_OFFICE, "")
        names = load_rivers()
        self._names = [names.get(c, c) for c in self._codes]

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        if self._names:
            return join_names(self._names)
        return watched_rivers_text([], self._office)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "mode": "selected" if self._codes else "prefecture",
            "rivers": list(self._names),
            "codes": list(self._codes),
            "prefecture": prefecture_name(self._office),
        }
