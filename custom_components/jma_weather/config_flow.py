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

from .tables import async_get_table

from .amedas_parse import default_station, station_choices
from .area import fetch_area, list_municipalities, list_offices, resolve_class10
from .const import (
    AMEDAS_AUTO, AMEDAS_TABLE_URL, CONF_AMEDAS_STATION, FORECAST_AREA_URL,
    CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_LATITUDE, CONF_LONGITUDE,
    CONF_OFFICE, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN,
    WARNING_FEED_URL,
)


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
            return self.async_create_entry(
                title=f"JMA {self._area_name}",
                data={
                    CONF_OFFICE: self._office,
                    CONF_CLASS20: self._class20,
                    CONF_CLASS10: class10,
                    CONF_AREA_NAME: self._area_name,
                    CONF_LATITUDE: user_input[CONF_LATITUDE],
                    CONF_LONGITUDE: user_input[CONF_LONGITUDE],
                },
            )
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

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return JmaOptionsFlow()


class JmaOptionsFlow(OptionsFlow):
    """更新間隔とアメダスの観測所を変える options flow。"""

    async def _station_choices(self) -> dict[str, str] | None:
        """観測所の選択肢。表が引けなければ None。"""
        hass = self.hass
        data = self.config_entry.data

        async def fetch(url: str) -> Any:
            return await _fetch_json_url(hass, url)

        try:
            table = await async_get_table(hass, AMEDAS_TABLE_URL, fetch)
            fa = await async_get_table(hass, FORECAST_AREA_URL, fetch)
            auto = default_station(fa, data[CONF_OFFICE], data.get(CONF_CLASS10, ""))
        except Exception:  # noqa: BLE001
            return None
        auto_name = (table.get(auto) or {}).get("kjName", auto)
        choices = {AMEDAS_AUTO: f"自動（{auto_name}）"}
        choices.update(station_choices(table, auto[:2]))
        current = self.config_entry.options.get(CONF_AMEDAS_STATION, AMEDAS_AUTO)
        if current not in choices and current in table:
            choices.update(station_choices({current: table[current]}, current[:2]))
        return choices

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        current_station = self.config_entry.options.get(CONF_AMEDAS_STATION, AMEDAS_AUTO)
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SCAN_INTERVAL: user_input[CONF_SCAN_INTERVAL],
                    CONF_AMEDAS_STATION: user_input.get(CONF_AMEDAS_STATION, current_station),
                },
            )
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        fields: dict = {
            vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(int, vol.Range(min=60))
        }
        choices = await self._station_choices()
        if choices is not None:
            default = current_station if current_station in choices else AMEDAS_AUTO
            fields[vol.Optional(CONF_AMEDAS_STATION, default=default)] = vol.In(choices)
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
