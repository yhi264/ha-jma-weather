"""DataUpdateCoordinator for JMA warnings."""
from __future__ import annotations

import datetime as dt
import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .amedas_parse import (
    ELEMENT_KEYS, ELEMENTS, HOURLY_KEYS, block_name, default_station, fill_candidates,
    parse_point, rain_step,
)
from .bosai_feed import parse_feed, relevant_entries
from .bosai_parse import parse_doshakei, parse_kirokuame, parse_tatsumaki
from .const import (
    AMEDAS_AUTO,
    AMEDAS_LATEST_URL,
    AMEDAS_POINT_URL,
    AMEDAS_SCAN_INTERVAL,
    AMEDAS_TABLE_URL,
    EVENT_AMEDAS,
    BOSAI_FEED_URL,
    DOMAIN,
    PRODUCT_DOSHA,
    PRODUCT_FUKEN,
    PRODUCT_SHUYAKU,
    PRODUCT_TATSUMAKI,
    EVENT_FORECAST,
    EVENT_INFO,
    EVENT_WARNING,
    FORECAST_AREA_URL,
    FORECAST_OFFICE_ALIAS,
    FORECAST_SCAN_INTERVAL,
    FORECAST_URL,
    OVERVIEW_URL,
    WARNING_FEED_URL,
    WEEK_AREA_URL,
)
from .events import diff_info, diff_warnings, is_older, merge_info_last
from .forecast_events import diff_days
from .forecast_parse import parse_forecast, parse_overview, resolve_areas
from .warning_r06 import parse_warnings_r06
from .tables import async_get_table

_LOGGER = logging.getLogger(__name__)

class JmaWarningCoordinator(DataUpdateCoordinator[dict[str, dict]]):
    """HAに1つの共有コーディネーター。VPWS50(全国)を1回取得し登録class20のみパース。"""

    def __init__(self, hass: HomeAssistant, session, scan_interval: int) -> None:
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_warning",
            update_interval=timedelta(seconds=scan_interval),
        )
        self._session = session
        self._areas: set[str] = set()
        self._area_names: dict[str, str] = {}
        # 前回の解析結果（イベントの比較用。メモリだけに持つ）
        self._last: dict[str, dict] = {}

    def register_area(self, class20_code: str, area_name: str = "") -> None:
        self._areas.add(class20_code)
        self._area_names[class20_code] = area_name

    def unregister_area(self, class20_code: str) -> None:
        self._areas.discard(class20_code)
        self._area_names.pop(class20_code, None)
        self._last.pop(class20_code, None)

    def has_areas(self) -> bool:
        return bool(self._areas)

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=60)
        ) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, dict]:
        try:
            feed = await self._fetch_text(WARNING_FEED_URL)
            entries = [e for e in parse_feed(feed) if e["product"] == PRODUCT_SHUYAKU]
            if not entries:
                raise UpdateFailed("VPWS50 not found in regular feed")
            latest = max(entries, key=lambda e: e["updated"])
            xml_text = await self._fetch_text(latest["url"])
        except UpdateFailed:
            raise
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"JMA warning(R06) fetch failed: {err}") from err
        data = parse_warnings_r06(xml_text, set(self._areas))
        last_rdt = next(iter(self._last.values()), {}).get("report_datetime", "")
        new_rdt = next(iter(data.values()), {}).get("report_datetime", "")
        if is_older(new_rdt, last_rdt):
            # 古いフィードの写し。比べず、センサーにも前回の（新しい）結果を出す
            return {**data, **self._last}
        for ev in diff_warnings(self._last, data):
            self.hass.bus.async_fire(
                EVENT_WARNING,
                {**ev, "area_name": self._area_names.get(ev["class20_code"], "")},
            )
        self._last = data
        return data


class JmaBosaiFeedCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """防災情報XMLフィードから1地点ぶんの防災気象情報を取得する。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class20_code: str,
        scan_interval: int,
        area_name: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_bosai_{class20_code}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self._session = session
        self._office_code = office_code
        self._class20_code = class20_code
        self._area_name = area_name
        # 前回の結果（イベントの比較用。None は未取得）
        self._last: dict[str, Any] | None = None

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            feed = await self._fetch_text(BOSAI_FEED_URL)
            entries = relevant_entries(parse_feed(feed), self._office_code)
            by_product = {e["product"]: e for e in entries}
            bodies: dict[str, str] = {}
            for prod, e in by_product.items():
                bodies[prod] = await self._fetch_text(e["url"])
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"JMA bosai fetch failed: {err}") from err

        now = self._now()
        empty = {"active": False, "info_type": "", "report_datetime": "", "headline": ""}

        if PRODUCT_DOSHA in bodies:
            doshakei = parse_doshakei(bodies[PRODUCT_DOSHA], self._class20_code)
        else:
            doshakei = {**empty, "target_areas": []}

        if PRODUCT_TATSUMAKI in bodies:
            tatsumaki = parse_tatsumaki(bodies[PRODUCT_TATSUMAKI], self._office_code, now)
        else:
            tatsumaki = {**empty, "valid_until": ""}

        if PRODUCT_FUKEN in bodies:
            kirokuame = parse_kirokuame(bodies[PRODUCT_FUKEN], now)
        else:
            kirokuame = dict(empty)

        data = {"doshakei": doshakei, "tatsumaki": tatsumaki, "kirokuame": kirokuame}
        for ev in diff_info(self._last, data):
            self.hass.bus.async_fire(
                EVENT_INFO,
                {**ev, "class20_code": self._class20_code, "area_name": self._area_name},
            )
        self._last = merge_info_last(self._last, data)
        return data


class JmaForecastCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとの天気予報（短期・週間）と天気概況。新しい報で jma_weather_forecast を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class10_code: str,
        class20_code: str,
        area_name: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_forecast_{class20_code}",
            update_interval=timedelta(seconds=FORECAST_SCAN_INTERVAL),
        )
        self._session = session
        self._office_code = office_code
        self._fetch_office = FORECAST_OFFICE_ALIAS.get(office_code, office_code)
        self._class10_code = class10_code
        self._class20_code = class20_code
        self._area_name = area_name
        # 地域の表から決めた地域・地点（起動後の最初の取得で引く）
        self._areas: dict[str, str] | None = None
        # 前回の報（イベントの比較用。None は未取得）
        self._last: dict[str, dict | None] = {"forecast": None, "overview": None}

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            if self._areas is None:
                fa = await async_get_table(self.hass, FORECAST_AREA_URL, self._fetch_json)
                wa = await self._fetch_json(WEEK_AREA_URL)
                self._areas = resolve_areas(fa, wa, self._office_code, self._class10_code)
            fc = parse_forecast(
                await self._fetch_json(FORECAST_URL.format(office=self._fetch_office)), self._areas
            )
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"JMA forecast fetch failed: {err}") from err
        # 概況は別に取り、失敗しても予報は止めない（前回の概況を使う）
        try:
            ov = parse_overview(
                await self._fetch_json(OVERVIEW_URL.format(office=self._fetch_office))
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("JMA overview fetch failed: %s", err)
            ov = self._last["overview"] or {"report_datetime": "", "headline": "", "text": ""}

        base = {
            "class10_code": self._class10_code,
            "class20_code": self._class20_code,
            "area_name": self._area_name,
        }
        fc, fc_new, fc_prev = self._take("forecast", fc)
        if fc_new:
            self.hass.bus.async_fire(EVENT_FORECAST, {
                **base, "kind": "forecast", "report_datetime": fc["report_datetime"],
                "days": fc["days"], "pop_slots": fc["pop_slots"],
                "changes": diff_days(fc_prev["days"], fc["days"], self._now().date()),
            })
        ov, ov_new, _ = self._take("overview", ov)
        if ov_new:
            self.hass.bus.async_fire(EVENT_FORECAST, {
                **base, "kind": "overview", "report_datetime": ov["report_datetime"],
                "headline": ov["headline"], "text": ov["text"],
            })
        return {"forecast": fc, "overview": ov}

    def _take(self, kind: str, cur: dict) -> tuple[dict, bool, dict | None]:
        """前回と比べ、(使う報, イベントを流すか, 前回) を返す。古い報は前回を使う。"""
        prev = self._last[kind]
        if not cur["report_datetime"]:
            # 発表時刻の無い報（取得失敗の代わりの空など）は記録せず、流さない
            return (prev or cur), False, prev
        if prev is not None and is_older(cur["report_datetime"], prev["report_datetime"]):
            return prev, False, prev
        self._last[kind] = cur
        fire = prev is not None and cur["report_datetime"] != prev["report_datetime"]
        return cur, fire, prev


# 項目ごとの時刻（parse_point の times）の持ち主
_TIME_ELEMENT = {"maxTemp": "temp", "minTemp": "temp", "gust": "wind"}


class JmaAmedasCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとのアメダスの最新の観測。雨の降り出し・やみで jma_weather_amedas を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class10_code: str,
        class20_code: str,
        area_name: str = "",
        station: str = AMEDAS_AUTO,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_amedas_{class20_code}",
            update_interval=timedelta(seconds=AMEDAS_SCAN_INTERVAL),
        )
        self._session = session
        self._office_code = office_code
        self._class10_code = class10_code
        self._class20_code = class20_code
        self._area_name = area_name
        self._station_opt = station or AMEDAS_AUTO
        self._station: str | None = None
        self._table: dict = {}
        self._cands: dict[str, list[tuple[str, float]]] = {}
        self._latest: dt.datetime | None = None
        self._used: dict[str, dt.datetime] = {}  # 前回使った観測所 → 観測時刻
        self._raining: bool | None = None
        self._rain_obs: dt.datetime | None = None
        self._rain_src: str | None = None
        self._failed = False

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._update()
        except Exception as err:  # noqa: BLE001
            self._failed = True
            raise UpdateFailed(f"JMA AMeDAS fetch failed: {err}") from err

    async def _setup(self) -> None:
        table = await async_get_table(self.hass, AMEDAS_TABLE_URL, self._fetch_json)
        fa = await async_get_table(self.hass, FORECAST_AREA_URL, self._fetch_json)
        st = self._station_opt
        if st == AMEDAS_AUTO or st not in table:
            st = default_station(fa, self._office_code, self._class10_code)
        self._table = table
        self._cands = {e: fill_candidates(table, st, e) for e in ELEMENTS}
        self._station = st

    async def _fetch_point(self, code: str, latest: dt.datetime, strict: bool = False) -> dict | None:
        """最新の時刻の区切り、無ければ 1 つ前の区切りの最新の観測。

        strict（選んだ観測所）のときは 404 以外の失敗を投げる。近くの観測所に
        黙って切り替わると、雨の判定が別の観測所の値で動いてしまうため。
        """
        for t in (latest, latest - timedelta(hours=3)):
            url = AMEDAS_POINT_URL.format(code=code, block=block_name(t))
            try:
                p = parse_point(await self._fetch_json(url))
            except aiohttp.ClientResponseError as err:
                if err.status != 404 and strict:
                    raise
                _LOGGER.debug("AMeDAS point %s: %s", url, err)
                continue
            except Exception as err:  # noqa: BLE001
                if strict:
                    raise
                _LOGGER.debug("AMeDAS point %s: %s", url, err)
                continue
            if p is not None:
                return p
        return None

    def _name(self, code: str) -> str:
        return (self._table.get(code) or {}).get("kjName", code)

    async def _update(self) -> dict[str, Any]:
        if self._station is None:
            await self._setup()
        latest = dt.datetime.fromisoformat((await self._fetch_text(AMEDAS_LATEST_URL)).strip())
        if (
            self.data is not None
            and latest == self._latest
            and self._used
            and all(t >= latest for t in self._used.values())
        ):
            return self.data

        cache: dict[str, dict | None] = {}

        async def get(code: str) -> dict | None:
            if code not in cache:
                cache[code] = await self._fetch_point(code, latest, strict=code == self._station)
            return cache[code]

        main = await get(self._station)
        values: dict[str, dict] = {}
        times: dict[str, dt.datetime | None] = {k: None for k in _TIME_ELEMENT}
        used: dict[str, dt.datetime] = {}
        if main is not None:
            used[self._station] = main["observed_at"]

        def put(key: str, p: dict, code: str, km: float) -> None:
            values[key] = {
                "value": p["values"][key],
                "station_code": code,
                "station_name": self._name(code),
                "distance_km": None if code == self._station else km,
                "quality": p["quality"].get(key),
                "observed_at": p["observed_at"],
            }

        for element, keys in ELEMENT_KEYS.items():
            for code, km in self._cands[element]:
                p = main if code == self._station else await get(code)
                if p is None or not any(p["values"].get(k) is not None for k in keys):
                    continue
                extra = tuple(k for k in HOURLY_KEYS if k != "weather") if element == "snow" else ()
                for k in (*keys, *extra):
                    if k in p["values"]:
                        put(k, p, code, km)
                for tk, el in _TIME_ELEMENT.items():
                    if el == element:
                        times[tk] = p["times"].get(tk)
                used[code] = p["observed_at"]
                break
        if main is not None and "weather" in main["values"] and "weather" not in values:
            put("weather", main, self._station, 0.0)
        if not values:
            raise UpdateFailed("no AMeDAS observation")

        self._latest = latest
        self._used = used
        self._judge_rain(values)
        self._failed = False
        return {
            "station": {"code": self._station, "name": self._name(self._station)},
            "observed_at": main["observed_at"] if main else None,
            "values": values,
            "times": times,
            "raining": self._raining,
            "rain_station": (
                {"code": values["precipitation10m"]["station_code"],
                 "name": values["precipitation10m"]["station_name"]}
                if "precipitation10m" in values else None
            ),
        }

    def _judge_rain(self, values: dict[str, dict]) -> None:
        src = values.get("precipitation10m") or values.get("precipitation1h")
        if src is None:
            return
        obs = src["observed_at"]
        if self._rain_obs is not None and obs <= self._rain_obs:
            return
        p10 = (values.get("precipitation10m") or {}).get("value")
        p1h = (values.get("precipitation1h") or {}).get("value")
        prev = self._raining
        if self._rain_src is not None and src["station_code"] != self._rain_src:
            # 降水の出どころの観測所が替わった回は、状態だけ決め直してイベントを流さない
            prev = None
        state, kind = rain_step(prev, p10, p1h)
        if kind and not self._failed:
            self.hass.bus.async_fire(EVENT_AMEDAS, {
                "class20_code": self._class20_code,
                "area_name": self._area_name,
                "kind": kind,
                "observed_at": obs.isoformat(),
                "station_code": src["station_code"],
                "station_name": src["station_name"],
                "precipitation10m": p10,
                "precipitation1h": p1h,
            })
        self._raining = state
        self._rain_obs = obs
        self._rain_src = src["station_code"]
