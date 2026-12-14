"""Config flow for JMA Weather."""
from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    LocationSelector, LocationSelectorConfig, NumberSelector, NumberSelectorConfig,
    NumberSelectorMode, SelectSelector, SelectSelectorConfig, SelectSelectorMode,
)

from .amedas_parse import default_station, resolve_station, station_choices, station_latlon
from .area import fetch_area, list_municipalities, list_offices, resolve_class10
from .const import (
    AMEDAS_AUTO, AMEDAS_TABLE_URL, CONF_AMEDAS_STATION, FORECAST_AREA_URL,
    CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_LATITUDE, CONF_LONGITUDE,
    CONF_KIKIKURU_RADIUS, CONF_NOWCAST_CUSTOM, CONF_NOWCAST_LOCATION, CONF_NOWCAST_THRESHOLD,
    DEFAULT_KIKIKURU_RADIUS,
    CONF_FEATURES, FEATURES, enabled_features,
    CONF_KOZUI_RIVERS, CONF_OFFICE, CONF_SCAN_INTERVAL, CONF_VOLCANOES, DEFAULT_SCAN_INTERVAL, DOMAIN,
    VOLCANO_LIST_URL, VOLCANO_NEAR_KM, WARNING_FEED_URL,
)
from .kozui_parse import load_rivers, river_label, watched_rivers_text
from .volcano_parse import volcano_points
from .tables import async_get_table


def _features_selector() -> SelectSelector:
    return SelectSelector(SelectSelectorConfig(
        options=list(FEATURES), multiple=True, translation_key="features", mode=SelectSelectorMode.LIST))


def _ordered(chosen) -> list[str]:
    """選んだ項目を表の順に（知らないキーは捨てる）。"""
    return [f for f in FEATURES if f in set(chosen or [])]


async def _fetch_json_url(hass, url: str) -> Any:
    """表の JSON を引く（オプションの画面用）。"""
    session = async_get_clientsession(hass)
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
        resp.raise_for_status()
        return await resp.json(content_type=None)


async def _test_warning(session: aiohttp.ClientSession) -> bool:
    """警報データ源（regular.xml）の到達性を検証。"""
    try:
        async with session.get(
            WARNING_FEED_URL, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            await resp.text()
        return True
    except Exception:  # noqa: BLE001
        return False


class JmaConfigFlow(ConfigFlow, domain=DOMAIN):
    """JMA Weather の config flow。"""

    VERSION = 1

    def __init__(self) -> None:
        self._area: dict[str, Any] = {}
        self._office: str = ""
        self._class20: str = ""
        self._area_name: str = ""
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        session = async_get_clientsession(self.hass)
        try:
            self._area = await fetch_area(session)
        except Exception:  # noqa: BLE001
            return self.async_abort(reason="cannot_connect")
        return await self.async_step_office()

    async def async_step_office(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            self._office = user_input[CONF_OFFICE]
            return await self.async_step_municipality()
        offices = list_offices(self._area)
        return self.async_show_form(
            step_id="office",
            data_schema=vol.Schema(
                {vol.Required(CONF_OFFICE): vol.In({c: n for c, n in offices})}
            ),
        )

    async def async_step_municipality(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            self._class20 = user_input[CONF_CLASS20]
            munis = dict(list_municipalities(self._area, self._office))
            self._area_name = munis.get(self._class20, self._class20)
            await self.async_set_unique_id(self._class20)
            self._abort_if_unique_id_configured()
            session = async_get_clientsession(self.hass)
            if not await _test_warning(session):
                return self.async_abort(reason="cannot_connect")
            return await self.async_step_location()
        munis = list_municipalities(self._area, self._office)
        return self.async_show_form(
            step_id="municipality",
            data_schema=vol.Schema(
                {vol.Required(CONF_CLASS20): vol.In({c: n for c, n in munis})}
            ),
        )

    async def async_step_location(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            class10 = resolve_class10(self._area, self._class20)
            self._data = {
                CONF_OFFICE: self._office,
                CONF_CLASS20: self._class20,
                CONF_CLASS10: class10,
                CONF_AREA_NAME: self._area_name,
                CONF_LATITUDE: user_input[CONF_LATITUDE],
                CONF_LONGITUDE: user_input[CONF_LONGITUDE],
            }
            return await self.async_step_features()
        return self.async_show_form(
            step_id="location",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LATITUDE, default=self.hass.config.latitude): vol.All(
                        vol.Coerce(float), vol.Range(min=-90, max=90)
                    ),
                    vol.Required(CONF_LONGITUDE, default=self.hass.config.longitude): vol.All(
                        vol.Coerce(float), vol.Range(min=-180, max=180)
                    ),
                }
            ),
        )

    async def async_step_features(self, user_input=None) -> ConfigFlowResult:
        """見る項目を選ぶ（警報・注意報と防災情報は常に見る）。"""
        if user_input is not None:
            return self.async_create_entry(
                title=f"JMA {self._area_name}",
                data=self._data,
                options={CONF_FEATURES: _ordered(user_input.get(CONF_FEATURES, []))},
            )
        return self.async_show_form(
            step_id="features",
            data_schema=vol.Schema({vol.Required(CONF_FEATURES, default=list(FEATURES)): _features_selector()}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return JmaOptionsFlow()


class JmaOptionsFlow(OptionsFlow):
    """更新間隔とアメダスの観測所を変える options flow。"""

    _volcano_field = False  # whether the volcano selector was shown (the list could be fetched)

    async def _tables(self) -> tuple[dict, dict] | None:
        """観測所の表と予報の地域の表。引けなければ None。"""
        hass = self.hass

        async def fetch(url: str) -> Any:
            return await _fetch_json_url(hass, url)

        try:
            table = await async_get_table(hass, AMEDAS_TABLE_URL, fetch)
            fa = await async_get_table(hass, FORECAST_AREA_URL, fetch)
        except Exception:  # noqa: BLE001
            return None
        return table, fa

    def _station_choices(self, table: dict, fa: dict) -> dict[str, str] | None:
        """観測所の選択肢。代表の観測所が決まらなければ None。"""
        data = self.config_entry.data
        try:
            auto = default_station(fa, data[CONF_OFFICE], data.get(CONF_CLASS10, ""))
        except ValueError:
            return None
        auto_name = (table.get(auto) or {}).get("kjName", auto)
        choices = {AMEDAS_AUTO: f"自動（{auto_name}）"}
        choices.update(station_choices(table, auto[:2]))
        current = self.config_entry.options.get(CONF_AMEDAS_STATION, AMEDAS_AUTO)
        if current not in choices and current in table:
            choices.update(station_choices({current: table[current]}, current[:2]))
        return choices

    def _station_location(self, table: dict, fa: dict) -> dict[str, float] | None:
        """ナウキャストの既定の座標（アメダスの観測所）。決まらなければ None。"""
        data = self.config_entry.data
        current = self.config_entry.options.get(CONF_AMEDAS_STATION, AMEDAS_AUTO)
        try:
            st = resolve_station(table, fa, data[CONF_OFFICE], data.get(CONF_CLASS10, ""), current)
            lat, lon = station_latlon(table[st])
        except (ValueError, KeyError):
            return None
        return {"latitude": lat, "longitude": lon}

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        opts = self.config_entry.options
        current_station = opts.get(CONF_AMEDAS_STATION, AMEDAS_AUTO)
        if user_input is not None:
            custom = bool(user_input.get(CONF_NOWCAST_CUSTOM, opts.get(CONF_NOWCAST_CUSTOM, False)))
            out: dict[str, Any] = {
                CONF_SCAN_INTERVAL: user_input[CONF_SCAN_INTERVAL],
                CONF_FEATURES: _ordered(user_input.get(CONF_FEATURES, sorted(enabled_features(opts)))),
                CONF_AMEDAS_STATION: user_input.get(CONF_AMEDAS_STATION, current_station),
                CONF_NOWCAST_CUSTOM: custom,
                CONF_NOWCAST_THRESHOLD: user_input.get(
                    CONF_NOWCAST_THRESHOLD, opts.get(CONF_NOWCAST_THRESHOLD, "1")),
                CONF_KIKIKURU_RADIUS: float(user_input.get(
                    CONF_KIKIKURU_RADIUS, opts.get(CONF_KIKIKURU_RADIUS, DEFAULT_KIKIKURU_RADIUS))),
            }
            rivers = list(user_input.get(CONF_KOZUI_RIVERS, []))  # left out when the selection is emptied
            if rivers:  # an empty choice is stored as no key (prefecture mode)
                out[CONF_KOZUI_RIVERS] = rivers
            if self._volcano_field:
                volcanoes = list(user_input.get(CONF_VOLCANOES, []))
            else:  # the list could not be fetched: keep the saved choice
                volcanoes = list(opts.get(CONF_VOLCANOES, []))
            if volcanoes:  # empty: automatic (target and nearby volcanoes)
                out[CONF_VOLCANOES] = volcanoes
            loc = user_input.get(CONF_NOWCAST_LOCATION) or opts.get(CONF_NOWCAST_LOCATION)
            if custom and loc:
                out[CONF_NOWCAST_LOCATION] = {
                    "latitude": float(loc["latitude"]), "longitude": float(loc["longitude"])}
            return self.async_create_entry(title="", data=out)
        current = opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        fields: dict = {
            vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(int, vol.Range(min=60)),
            vol.Required(CONF_FEATURES, default=_ordered(enabled_features(opts))): _features_selector(),
        }
        tables = await self._tables()
        choices = self._station_choices(*tables) if tables else None
        if choices is not None:
            default = current_station if current_station in choices else AMEDAS_AUTO
            fields[vol.Optional(CONF_AMEDAS_STATION, default=default)] = vol.In(choices)
        map_default = opts.get(CONF_NOWCAST_LOCATION) or (
            self._station_location(*tables) if tables else None)
        if map_default is not None:
            fields[vol.Optional(CONF_NOWCAST_CUSTOM, default=bool(opts.get(CONF_NOWCAST_CUSTOM, False)))] = bool
            fields[vol.Optional(CONF_NOWCAST_LOCATION, default=dict(map_default))] = LocationSelector(
                LocationSelectorConfig(radius=False))
        fields[vol.Optional(CONF_NOWCAST_THRESHOLD, default=opts.get(CONF_NOWCAST_THRESHOLD, "1"))] = (
            SelectSelector(SelectSelectorConfig(
                options=["1", "0"], translation_key="rain_threshold", mode=SelectSelectorMode.LIST)))
        fields[vol.Optional(CONF_KIKIKURU_RADIUS, default=float(
            opts.get(CONF_KIKIKURU_RADIUS, DEFAULT_KIKIKURU_RADIUS)))] = NumberSelector(
            NumberSelectorConfig(min=0.5, max=10, step=0.5, unit_of_measurement="km",
                                 mode=NumberSelectorMode.BOX))
        names = await self.hass.async_add_executor_job(load_rivers)
        fields[vol.Optional(CONF_KOZUI_RIVERS, description={
            "suggested_value": list(opts.get(CONF_KOZUI_RIVERS, []))})] = SelectSelector(
            SelectSelectorConfig(
                options=[{"value": c, "label": river_label(c, n)} for c, n in names.items()],
                multiple=True, mode=SelectSelectorMode.DROPDOWN))
        chosen = list(opts.get(CONF_VOLCANOES, []))
        points = await self._volcano_points()
        self._volcano_field = bool(points)
        if points:
            fields[vol.Optional(CONF_VOLCANOES, description={"suggested_value": chosen})] = SelectSelector(
                SelectSelectorConfig(
                    options=[{"value": c, "label": n} for c, (n, _ll) in
                             sorted(points.items(), key=lambda kv: kv[0])],
                    multiple=True, mode=SelectSelectorMode.DROPDOWN))
        river_names = [names.get(c, c) for c in opts.get(CONF_KOZUI_RIVERS, [])]
        running = self._running_volcanoes()
        if running is not None:
            volcano_text = running
        elif chosen:
            volcano_text = "、".join((points.get(c) or (c, None))[0] for c in chosen)
        else:
            volcano_text = f"自動（市町村が対象の火山と {VOLCANO_NEAR_KM:g} km 以内の火山）"
        feats = enabled_features(opts)
        placeholders = {
            "rivers": (watched_rivers_text(river_names, self.config_entry.data.get(CONF_OFFICE, ""))
                       if "kozui" in feats else "見ていません"),
            "volcanoes": volcano_text if "volcano" in feats else "見ていません",
        }
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields),
                                    description_placeholders=placeholders)

    def _running_volcanoes(self) -> str | None:
        """動いている地点が今見ている火山の名前。まだ取れていなければ None。"""
        rt = getattr(self.config_entry, "runtime_data", None)
        data = getattr(getattr(rt, "volcano", None), "data", None)
        if not data or "watched" not in data:
            return None
        names = [v.get("name") or v.get("code", "") for v in data["watched"]]
        return "、".join(names) if names else "なし"

    async def _volcano_points(self) -> dict:
        """火山の一覧（コード → (名前, 座標)）。引けなければ空。"""
        hass = self.hass

        async def fetch(url: str) -> Any:
            return await _fetch_json_url(hass, url)

        try:
            return volcano_points(await async_get_table(hass, VOLCANO_LIST_URL, fetch))
        except Exception:  # noqa: BLE001
            return {}
