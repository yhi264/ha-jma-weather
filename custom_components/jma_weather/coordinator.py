"""DataUpdateCoordinator for JMA warnings."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .amedas_parse import (
    ELEMENT_KEYS, ELEMENTS, HOURLY_KEYS, block_name, fill_candidates, parse_point, rain_step,
    resolve_station, station_latlon,
)
from .amedas_parse import distance_km as gc_km
from .bosai_feed import parse_feed, relevant_entries
from .bosai_parse import parse_kirokuame, parse_tatsumaki
from .const import (
    EVENT_KOZUI,
    NOWCAST_TIMES_TTL,
    KOZUI_FEED_LONG_URL,
    KOZUI_FEED_URL,
    KOZUI_MAX_AGE_H,
    KOZUI_PARALLEL,
    KOZUI_SCAN_INTERVAL,
    KOZUI_SHORT_SPAN_H,
    FETCH_WARN_AFTER,
    TYPHOON_REPORT_RE,
    VOLCANO_RECENT_H,
    VOLCANO_REPORT_RE,
    EVENT_VOLCANO,
    VOLCANO_FEED_URL,
    VOLCANO_LIST_URL,
    VOLCANO_NEAR_KM,
    VOLCANO_PRODUCTS,
    VOLCANO_SCAN_INTERVAL,
    VOLCANO_TTL,
    VOLCANO_WARNING_URL,
    EVENT_TYPHOON,
    PRODUCT_TYPHOON_PROB,
    FEED_TTL,
    TYPHOON_FEED_URLS,
    TYPHOON_MAX_AGE_H,
    TYPHOON_PRODUCT_RE,
    TYPHOON_PROB_MAX_AGE_H,
    TYPHOON_SCAN_INTERVAL,
    AMEDAS_AUTO,
    AMEDAS_LATEST_URL,
    AMEDAS_POINT_URL,
    AMEDAS_SCAN_INTERVAL,
    AMEDAS_TABLE_URL,
    EVENT_AMEDAS,
    EVENT_NOWCAST,
    EVENT_KIKIKURU,
    EVENT_TEXT,
    TEXT_BODY_MAX_TRIES,
    TEXT_BODY_URL,
    TEXT_INDEX_TTL,
    TEXT_INDEX_URL,
    TEXT_LATEST_HOURS,
    TEXT_SCAN_INTERVAL,
    KIKIKURU_DATA_URL,
    KIKIKURU_MAX_AGE_MINUTES,
    KIKIKURU_SCAN_INTERVAL,
    KIKIKURU_TIMES_TTL,
    KIKIKURU_TIMES_URL,
    KIKIKURU_ZOOM,
    BOSAI_FEED_URL,
    HEAVY_RAIN_MM_H,
    NOWCAST_GATE_MINUTES,
    NOWCAST_MAX_AGE_MINUTES,
    NOWCAST_SCAN_INTERVAL,
    NOWCAST_TILE_URL,
    NOWCAST_TIMES_URL,
    DOMAIN,
    KIROKU_DEDUP_SEC,
    PRODUCT_FUKEN,
    PRODUCT_SOKUHO,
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
import re

from .kozui_parse import load_rivers, newer, parse_vxko
from .typhoon_parse import (
    distance_km as tc_distance_km,
    in_storm as tc_in_storm,
    is_ended as tc_is_ended,
    is_typhoon,
    parse_vpta,
    parse_vptw,
    prob_for,
    warning_area_eta,
)
from .volcano_parse import (
    ash_heavy,
    ash_rank,
    levels_for,
    parse_ash,
    parse_vfvo50,
    parse_vfvo56,
    parse_vfvo70,
    volcano_points,
    watched_volcanoes,
)
from .failures import (
    FETCH_ERRORS,
    FETCH_LIKE_ERRORS,
    PARSE_ERRORS,
    FailureLog,
    is_bad_report,
    note_parse_failure,
    note_parse_ok,
    prune_bad_reports,
)
from .events import diff_info, diff_warnings, is_older, merge_info_last
from .forecast_events import diff_days
from .forecast_parse import carry_over, parse_forecast, parse_overview, resolve_areas
from .kikikuru_parse import (
    RISK_COLORS,
    alert_level,
    decode_mvt,
    level_label,
    line_within,
    max_level_near,
    risk_time,
    tile_xy_to_latlon,
    tiles_for_radius,
)
from .nowcast_parse import (
    RAIN_COLORS, THUNDER_COLORS, TORNADO_COLORS, EventGate, classify, n3_times, parse_time,
    rain_times, summarize, tile_pixel,
)
from .warning_r06 import parse_warnings_r06
from .area import AREA_URL, resolve_class15
from .tables import async_get_fresh, async_get_river, async_get_table, async_get_tile
from .text_parse import body_names, center_of, latest_report, parse_text_xml, row_tags, select_rows, senjo_active

_LOGGER = logging.getLogger(__name__)

def _err_text(err: BaseException) -> str:
    """ログ用の例外の文字列。URL（タイル・観測所など場所の手がかり）を含めない。"""
    if isinstance(err, aiohttp.ClientResponseError):
        return f"HTTP {err.status}"
    if isinstance(err, UpdateFailed):
        return str(err)
    return type(err).__name__


def _coordinator_name(kind: str, log_id: str) -> str:
    """コーディネーターのログ名。市町村コードを含めず、エントリー ID の末尾 6 文字で区別する。"""
    return f"{DOMAIN}_{kind}_{log_id}" if log_id else f"{DOMAIN}_{kind}"


class _EventsAfterUpdate:
    """イベントを待ち行列に積み、状態の更新（リスナーの通知）の後に流す mixin。

    HA は取得した data を保存してから async_update_listeners を呼ぶ。
    そこで super() の後にイベントを流せば、イベントの受け手が
    coordinator.data やエンティティの状態を読むとき、新しい値が見える。
    成功から失敗に変わった回も HA はリスナーを呼ぶので、例外の前に積んだイベントは data が変わらないまま流れる（前と同じ）。
    """

    _pending_events: list[tuple[str, dict]]

    def _queue_event(self, event_type: str, data: dict) -> None:
        self._pending_events.append((event_type, data))

    @callback
    def async_update_listeners(self) -> None:
        try:
            super().async_update_listeners()  # type: ignore[misc]
        finally:
            # flush even if a listener raised
            pending, self._pending_events = self._pending_events, []
            for event_type, data in pending:
                self.hass.bus.async_fire(event_type, data)  # type: ignore[attr-defined]


class JmaWarningCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, dict]]):
    """HAに1つの共有コーディネーター。VPWS50(全国)を1回取得し登録class20のみパース。"""

    def __init__(self, hass: HomeAssistant, session, scan_interval: int) -> None:
        # config_entry=None: 作った地点の entry に結び付けない。結び付くと、その地点を
        # reload・unload したときに HA が async_shutdown を呼び、共有のまま全地点の更新が止まる
        # （2026-12-11 の本番）。止めるのは最後の地点が外れたとき（async_unload_entry）。
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_warning",
            update_interval=timedelta(seconds=scan_interval),
            config_entry=None,
        )
        self._pending_events: list[tuple[str, dict]] = []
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
        self._pending_events = []
        try:
            feed = await self._fetch_text(WARNING_FEED_URL)
            parsed_feed = await self.hass.async_add_executor_job(parse_feed, feed)
            entries = [e for e in parsed_feed if e["product"] == PRODUCT_SHUYAKU]
            if not entries:
                raise UpdateFailed("VPWS50 not found in regular feed")
            latest = max(entries, key=lambda e: e["updated"])
            xml_text = await self._fetch_text(latest["url"])
        except UpdateFailed:
            raise
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"JMA warning(R06) fetch failed: {_err_text(err)}") from None
        # 全国の電文は 1.4 MB・約 53,000 要素あるので、イベントループの上で解析しない
        areas = set(self._areas)
        parsed = await self.hass.async_add_executor_job(parse_warnings_r06, xml_text, areas)
        # 解析の間に地点が外れたり足されたりする。外れた地点は捨て、足された地点は別の更新の結果を保つ
        data = {c: v for c, v in parsed.items() if c in self._areas}
        data.update({c: self._last[c] for c in self._areas - areas if c in self._last})
        last_rdt = next(iter(self._last.values()), {}).get("report_datetime", "")
        new_rdt = next(iter(data.values()), {}).get("report_datetime", "")
        if is_older(new_rdt, last_rdt):
            # 古いフィードの写し。比べず、センサーにも前回の（新しい）結果を出す
            return {**data, **self._last}
        for ev in diff_warnings(self._last, data):
            self._queue_event(
                EVENT_WARNING,
                {**ev, "area_name": self._area_names.get(ev["class20_code"], "")},
            )
        self._last = data
        return data


def _parse_report_dt(s: str) -> dt.datetime | None:
    try:
        d = dt.datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else None


class JmaBosaiFeedCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """防災情報XMLフィードから1地点ぶんの防災気象情報を取得する。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class20_code: str,
        scan_interval: int,
        area_name: str = "",
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("bosai", log_id),
            update_interval=timedelta(seconds=scan_interval),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._office_code = office_code
        self._class20_code = class20_code
        self._area_name = area_name
        self._feed_ttl = FEED_TTL
        # 前回の結果（イベントの比較用。None は未取得）
        self._last: dict[str, Any] | None = None
        # 地点を対象にした最後の竜巻注意情報（同じ府県の別の地域だけの報が後に来ても、期限まで保つ）
        self._tatsumaki_hold: dict[str, Any] | None = None
        # 電文の本文の文字列（種類 → (URL, 本文)）。取得に失敗した周期は、これを解析し直す
        self._body_cache: dict[str, tuple[str, str]] = {}
        self._body_failures = FailureLog(_LOGGER, warn_after=3, give_up_after=None)
        self._kiroku_dedup_sec = KIROKU_DEDUP_SEC
        # 最初の回に本文が取れず写しも無かった種類 → その回の時刻。その時刻以前の報は流さない
        self._startup_missing: dict[str, dt.datetime] = {}

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    def _select_tatsumaki(self, latest: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
        """最新の報が地点を対象にしない（targets_area が False）とき、対象にした前の報を期限まで使う。

        対象にしない報はセンサーにもイベントにも出さない（前の報が無ければ空にする）。
        """
        if latest.get("targets_area") is not False:
            if latest.get("targets_area") and latest.get("active"):
                self._tatsumaki_hold = latest
            return latest
        hold = self._tatsumaki_hold
        if hold is None:
            return {"active": False, "info_type": "", "report_datetime": "", "headline": "",
                    "valid_until": "", "target_areas": [], "targets_area": None}
        until = None
        try:
            until = dt.datetime.fromisoformat(hold.get("valid_until") or "")
        except ValueError:
            pass
        return {**hold, "active": until is not None and now < until}

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            feed = await _feed_entries(self.hass, self._session, BOSAI_FEED_URL, self._feed_ttl, self._fetch_text)
            entries = relevant_entries(feed, self._office_code)
            by_product = {e["product"]: e for e in entries}
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"JMA bosai fetch failed: {_err_text(err)}") from None

        # 本文は 1 つずつ取る。失敗した種類は前に取れた本文を使う（無ければその種類を外す）。
        # 最初の回（_last が None）に外した種類は _startup_missing に回の時刻を記録する。外したまま
        # 「報なし」を記録すると、次に本文が取れた回に再起動の前の報が新しい報として流れるため、
        # その時刻以前の報だけをイベントにしない（回は失敗にしない）。
        first_run = self._last is None
        now = self._now()
        bodies: dict[str, str] = {}
        fetched: set[str] = set()
        for prod, e in by_product.items():
            cached = self._body_cache.get(prod)
            try:
                text = await self._fetch_text(e["url"])
            except Exception as err:  # noqa: BLE001
                self._body_failures.failed(prod, e["url"].rsplit("/", 1)[-1])
                _LOGGER.debug("JMA bosai body fetch failed: %s", _err_text(err))
                if cached is not None:
                    bodies[prod] = cached[1]
                elif first_run:
                    self._startup_missing[prod] = now
                continue
            fetched.add(prod)
            self._body_failures.ok(prod)
            self._body_cache[prod] = (e["url"], text)
            bodies[prod] = text
        self._body_cache = {p: v for p, v in self._body_cache.items() if p in by_product}
        self._body_failures.prune(set(by_product))
        empty = {"active": False, "info_type": "", "report_datetime": "", "headline": ""}

        if PRODUCT_TATSUMAKI in bodies:
            tatsumaki = self._select_tatsumaki(
                parse_tatsumaki(bodies[PRODUCT_TATSUMAKI], self._office_code, now, self._class20_code),
                now,
            )
        else:
            tatsumaki = {**empty, "valid_until": ""}

        # 記録的短時間大雨: 旧形式（府県気象情報）と新形式（府県気象防災速報）の新しい方
        kirokuame = dict(empty)
        for prod in (PRODUCT_FUKEN, PRODUCT_SOKUHO):
            if prod not in bodies:
                continue
            k = parse_kirokuame(bodies[prod], now, prod)
            if k.get("report_datetime") and k["report_datetime"] > (kirokuame.get("report_datetime") or ""):
                kirokuame = k

        data = {"tatsumaki": tatsumaki, "kirokuame": kirokuame}
        for ev in diff_info(self._last, data, self._kiroku_dedup_sec):
            origin = PRODUCT_TATSUMAKI if ev["kind"] == "tatsumaki" else ev.get("source", "")
            since = self._startup_missing.get(origin)
            if since is not None:
                rdt = _parse_report_dt(ev.get("report_datetime", ""))
                if rdt is None or rdt <= since:
                    _LOGGER.debug("JMA bosai event suppressed (body missing at startup): %s", ev["kind"])
                    continue
            self._queue_event(
                EVENT_INFO,
                {**ev, "class20_code": self._class20_code, "area_name": self._area_name},
            )
        self._last = merge_info_last(self._last, data, self._kiroku_dedup_sec)
        # 本文が取れた種類、フィードから消えた種類は、もう抑えない
        for prod in list(self._startup_missing):
            if prod in fetched or prod not in by_product:
                del self._startup_missing[prod]
        return data


class JmaForecastCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとの天気予報（短期・週間）と天気概況。新しい報で jma_weather_forecast を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class10_code: str,
        class20_code: str,
        area_name: str = "",
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("forecast", log_id),
            update_interval=timedelta(seconds=FORECAST_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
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

    @callback
    def async_start_ticks(self) -> CALLBACK_TYPE:
        """JST 0・6・12・18 時に取得せず表示だけ更新する（今日の日と今の枠の切り替わり）。"""
        return async_track_utc_time_change(
            self.hass, self._tick, hour=[3, 9, 15, 21], minute=0, second=1
        )

    @callback
    def _tick(self, _now: dt.datetime) -> None:
        if self.data:
            self.async_update_listeners()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            if self._areas is None:
                fa = await async_get_table(self.hass, FORECAST_AREA_URL, self._fetch_json)
                wa = await self._fetch_json(WEEK_AREA_URL)
                self._areas = resolve_areas(fa, wa, self._office_code, self._class10_code)
            fc = parse_forecast(
                await self._fetch_json(FORECAST_URL.format(office=self._fetch_office)), self._areas
            )
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"JMA forecast fetch failed: {_err_text(err)}") from None
        # 概況は別に取り、失敗しても予報は止めない（前回の概況を使う）
        try:
            ov = parse_overview(
                await self._fetch_json(OVERVIEW_URL.format(office=self._fetch_office))
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("JMA overview fetch failed: %s", _err_text(err))
            ov = self._last["overview"] or {"report_datetime": "", "headline": "", "text": ""}

        base = {
            "class10_code": self._class10_code,
            "class20_code": self._class20_code,
            "area_name": self._area_name,
        }
        fc = carry_over(self._last["forecast"], fc, self._now().date())
        fc, fc_new, fc_prev = self._take("forecast", fc)
        if fc_new:
            self._queue_event(EVENT_FORECAST, {
                **base, "kind": "forecast", "report_datetime": fc["report_datetime"],
                "days": fc["days"], "pop_slots": fc["pop_slots"],
                "changes": diff_days(fc_prev["days"], fc["days"], self._now().date()),
            })
        ov, ov_new, _ = self._take("overview", ov)
        if ov_new:
            self._queue_event(EVENT_FORECAST, {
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


class JmaAmedasCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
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
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("amedas", log_id),
            update_interval=timedelta(seconds=AMEDAS_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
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
        self._pending_events = []
        try:
            return await self._update()
        except Exception as err:  # noqa: BLE001
            self._failed = True
            raise UpdateFailed(f"JMA AMeDAS fetch failed: {_err_text(err)}") from None

    async def _setup(self) -> None:
        table = await async_get_table(self.hass, AMEDAS_TABLE_URL, self._fetch_json)
        fa = await async_get_table(self.hass, FORECAST_AREA_URL, self._fetch_json)
        st = resolve_station(table, fa, self._office_code, self._class10_code, self._station_opt)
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
            which = "latest" if t is latest else "previous block"
            try:
                p = parse_point(await self._fetch_json(url))
            except aiohttp.ClientResponseError as err:
                if err.status != 404 and strict:
                    raise
                _LOGGER.debug("AMeDAS point (%s): %s", which, _err_text(err))
                continue
            except Exception as err:  # noqa: BLE001
                if strict:
                    raise
                _LOGGER.debug("AMeDAS point (%s): %s", which, _err_text(err))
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
            values["weather"]["observed_at"] = main["hourly_at"]["weather"]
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
            self._queue_event(EVENT_AMEDAS, {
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


_RAIN_RANGE = {v: r for _, (v, r) in RAIN_COLORS}
_RAIN_RANGE[0.0] = "0"
_UNKNOWN_COLOUR = object()  # the pixel had a colour not in the table
# element -> (zoom, colour table, nd layer)
_NC_LAYERS = {
    "hrpns": (10, RAIN_COLORS, "hrpns_nd"),
    "thns": (8, THUNDER_COLORS, "thns_nd"),
    "trns": (8, TORNADO_COLORS, "trns_nd"),
}


def _read_pixel(png: bytes, px: int, py: int) -> tuple[int, int, int, int]:
    """PNG の 1 画素を RGBA で読む（executor で呼ぶ）。"""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(png)) as im:
        return im.convert("RGBA").getpixel((px, py))


class JmaNowcastCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとのナウキャスト（雨・雷・竜巻）。新しい予測で jma_weather_nowcast を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class10_code: str,
        class20_code: str,
        area_name: str = "",
        station: str = AMEDAS_AUTO,
        location: tuple[float, float] | None = None,
        threshold: float = 1.0,
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("nowcast", log_id),
            update_interval=timedelta(seconds=NOWCAST_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._office_code = office_code
        self._class10_code = class10_code
        self._class20_code = class20_code
        self._area_name = area_name
        self._station_opt = station or AMEDAS_AUTO
        self._location = location
        self._threshold = threshold
        self._source: str | None = None
        self._prev: dict[str, dict | None] = {"rain": None, "thunder": None, "tornado": None}
        self._prev_base: dict[str, str | None] = {"rain": None, "thunder": None, "tornado": None}
        self._gates = {k: EventGate(NOWCAST_GATE_MINUTES) for k in (
            "rain_approaching", "heavy_rain_approaching", "thunder_approaching", "tornado_approaching")}
        # an element may fire events only after it was evaluated on good data last round
        self._ready: dict[str, bool] = {"rain": False, "thunder": False, "tornado": False}
        self._times_ttl = NOWCAST_TIMES_TTL
        self._warned_colors: set[tuple] = set()

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _fetch_tile(self, url: str) -> bytes | None:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            return await resp.read()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            data = await self._update()
        except Exception as err:  # noqa: BLE001
            self._ready = dict.fromkeys(self._ready, False)
            raise UpdateFailed(f"JMA nowcast fetch failed: {_err_text(err)}") from None
        return data

    async def _fetch_times(self, _url: str) -> tuple[Any, Any, Any]:
        """N1・N2・N3 の時刻の一覧を 1 組で取る（地点の間で共有し、組がずれないようにする）。"""
        return tuple([await self._fetch_json(NOWCAST_TIMES_URL.format(n)) for n in ("N1", "N2", "N3")])

    async def async_location(self) -> tuple[tuple[float, float], str]:
        """ナウキャストの座標と location_source（まだなら決める）。キキクルが使う。"""
        if self._source is None:
            await self._resolve_location()
        return self._location, self._source

    async def _resolve_location(self) -> None:
        if self._location is not None:
            self._source = "option"
            return
        table = await async_get_table(self.hass, AMEDAS_TABLE_URL, self._fetch_json)
        fa = await async_get_table(self.hass, FORECAST_AREA_URL, self._fetch_json)
        st = resolve_station(table, fa, self._office_code, self._class10_code, self._station_opt)
        self._location = station_latlon(table[st])
        self._source = f"amedas:{table[st].get('kjName', st)}"

    async def _pixel(self, element: str, base: str, valid: str) -> Any:
        """タイルの地点の画素を段階にする。404 は None、表に無い色は _UNKNOWN_COLOUR（例外は投げる）。"""
        z, table, _ = _NC_LAYERS[element]
        x, y, px, py = tile_pixel(self._location[0], self._location[1], z)
        url = NOWCAST_TILE_URL.format(base=base, valid=valid, element=element, z=z, x=x, y=y)
        png = await async_get_tile(self.hass, url, self._fetch_tile)
        if png is None:
            return None
        rgba = await self.hass.async_add_executor_job(_read_pixel, png, px, py)
        value = classify(rgba, table)
        if value is None and rgba[:3] not in self._warned_colors:
            self._warned_colors.add(rgba[:3])
            _LOGGER.warning("Unknown nowcast colour %s in %s", rgba, element)
        return _UNKNOWN_COLOUR if value is None else value

    async def _nd(self, element: str, base: str) -> bool:
        """いまのタイルの地点が観測の欠けか。"""
        z, _, nd = _NC_LAYERS[element]
        x, y, px, py = tile_pixel(self._location[0], self._location[1], z)
        url = NOWCAST_TILE_URL.format(base=base, valid=base, element=nd, z=z, x=x, y=y)
        png = await async_get_tile(self.hass, url, self._fetch_tile)
        if png is None:
            return False
        rgba = await self.hass.async_add_executor_job(_read_pixel, png, px, py)
        return rgba[3] != 0

    @staticmethod
    def _missing(basetime: dt.datetime) -> dict[str, Any]:
        """欠け・古いときの形（値は全部 None）。"""
        return {"basetime": basetime, "now": None, "max": None, "max_at": None,
                "start_in": None, "any": None, "complete": False, "missing": True}

    async def _element(self, element: str, base: str, valids: list[str], threshold: float) -> dict:
        """1 つの要素のいまと予測を読んで要約する。いまのタイルが無ければ例外。"""
        bt = parse_time(base)
        out = self._missing(bt)
        if self._now() - bt > timedelta(minutes=NOWCAST_MAX_AGE_MINUTES):
            return out
        if await self._nd(element, base):
            return out
        values = []
        for i, v in enumerate(valids):
            try:
                val = await self._pixel(element, base, v)
            except Exception:  # noqa: BLE001
                if i == 0:
                    raise
                val = None
            if i == 0 and val is None:
                raise UpdateFailed(f"nowcast {element} tile for now is missing")
            if val is _UNKNOWN_COLOUR:
                if i == 0:
                    return out  # cannot tell what is happening now: unknown, not a failure
                val = None
            values.append((parse_time(v), val))
        rain = element == "hrpns"
        nums = [(t, (v[0] if rain else v) if v is not None else None) for t, v in values]
        s = summarize(bt, nums, threshold)
        if rain:
            s["now"] = values[0][1]
            s["max"] = None if s["max"] is None else (s["max"], _RAIN_RANGE.get(s["max"], ""))
        s["series"] = nums
        out.update(s)
        out["missing"] = False
        return out

    async def _update(self) -> dict[str, Any]:
        if self._source is None:
            await self._resolve_location()
        n1, n2, n3 = await async_get_fresh(
            self.hass, NOWCAST_TIMES_URL.format("all"), self._fetch_times, self._times_ttl)
        rt = rain_times(n1, n2)
        if rt is None:
            raise UpdateFailed("nowcast rain times are not aligned")
        result = dict(self._prev)
        if rt[0] != self._prev_base["rain"] or self._prev["rain"] is None:
            result["rain"] = await self._element("hrpns", rt[0], rt[1], self._threshold)
            self._prev_base["rain"] = rt[0]
        tt = n3_times(n3)
        failed = {"rain": False, "thunder": False, "tornado": False}
        for key, element in (("thunder", "thns"), ("tornado", "trns")):
            if tt is None:
                failed[key] = True
                continue
            if tt[0] == self._prev_base[key] and self._prev[key] is not None:
                continue
            try:
                result[key] = await self._element(element, tt[0], tt[1], 1.0)
                self._prev_base[key] = tt[0]
            except Exception as err:  # noqa: BLE001
                failed[key] = True
                _LOGGER.debug("nowcast %s failed: %s", element, _err_text(err))
        for key in ("rain", "thunder", "tornado"):
            el = result.get(key)
            if el and not el["missing"] and self._now() - el["basetime"] > timedelta(
                    minutes=NOWCAST_MAX_AGE_MINUTES):
                result[key] = self._missing(el["basetime"])
        emit = dict(self._ready)
        self._events(result, emit)
        for key in self._ready:
            el = result.get(key)
            self._ready[key] = el is not None and not el["missing"] and not failed[key]
        self._prev = {k: result.get(k) for k in ("rain", "thunder", "tornado")}
        return {"location_source": self._source, **self._prev}

    def _fire(self, kind: str, basetime: dt.datetime, extra: dict) -> None:
        self._queue_event(EVENT_NOWCAST, {
            "class20_code": self._class20_code,
            "area_name": self._area_name,
            "kind": kind,
            "basetime": basetime.isoformat(),
            **extra,
        })

    def _events(self, data: dict, emit: dict[str, bool]) -> None:
        rain = data.get("rain")
        if rain and not rain["missing"]:
            now = rain["basetime"]
            approaching = rain["start_in"] is not None and rain["start_in"] > 0
            if self._gates["rain_approaching"].step(approaching, now, emit["rain"]):
                self._fire("rain_approaching", now, {
                    "minutes": rain["start_in"], "max_mm_h": rain["max"][0], "max_range": rain["max"][1]})
            heavy = summarize(now, rain["series"], HEAVY_RAIN_MM_H)
            if self._gates["heavy_rain_approaching"].step(heavy["any"], now, emit["rain"]):
                self._fire("heavy_rain_approaching", now, {
                    "minutes": heavy["start_in"], "max_mm_h": rain["max"][0], "max_range": rain["max"][1]})
        for key, kind, level in (("thunder", "thunder_approaching", 2), ("tornado", "tornado_approaching", 1)):
            el = data.get(key)
            if not el or el["missing"]:
                continue
            now = el["basetime"]
            s = summarize(now, el["series"], level)
            if self._gates[kind].step(s["any"], now, emit[key]):
                self._fire(kind, now, {"level": el["max"], "minutes": s["start_in"]})


_KIKIKURU_ELEMENTS = ("land", "inund", "flood", "river")


def _feature_level(props: dict) -> int | None:
    """地物の level。無ければ None（数えない）。数字でも数字の文字列でもなければ例外（要素を unknown に）。"""
    level = props.get("level")
    if level is None:
        return None
    if isinstance(level, bool):
        raise ValueError(f"unexpected level {level!r}")
    if isinstance(level, (int, float)):
        return int(level)
    try:
        return int(float(str(level)))
    except ValueError as err:
        raise ValueError(f"unexpected level {level!r}") from err


class JmaKikikuruCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとのキキクル（土砂・浸水・洪水）と指定河川洪水予報。段階の変化で jma_weather_kikikuru を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        class20_code: str,
        area_name: str,
        nowcast: JmaNowcastCoordinator,
        radius_km: float = 2.0,
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("kikikuru", log_id),
            update_interval=timedelta(seconds=KIKIKURU_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._class20_code = class20_code
        self._area_name = area_name
        self._nowcast = nowcast
        self.radius_km = radius_km
        self._source: str | None = None
        self._base: str | None = None
        self._basetime: dt.datetime | None = None
        self._result: dict[str, dict] = {el: self._unknown(el) for el in _KIKIKURU_ELEMENTS}
        self._prev_level: dict[str, int | None] = {el: None for el in _KIKIKURU_ELEMENTS}
        self._el_failed: dict[str, bool] = {el: False for el in _KIKIKURU_ELEMENTS}
        self._first = True
        self._warned_colors: set[tuple] = set()
        self._times_ttl = KIKIKURU_TIMES_TTL

    @staticmethod
    def _unknown(element: str) -> dict:
        return {"level": None, "areas": []} if element == "river" else {"level": None}

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _fetch_tile(self, url: str) -> bytes | None:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            return await resp.read()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            data = await self._update()
        except Exception as err:  # noqa: BLE001
            # forget the levels so the first success afterwards does not compare across the outage
            self._prev_level = {el: None for el in _KIKIKURU_ELEMENTS}
            raise UpdateFailed(f"JMA kikikuru fetch failed: {_err_text(err)}") from None
        return data

    def _url(self, t: tuple[str, str, str], element: str) -> str:
        return KIKIKURU_DATA_URL.format(base=t[0], member=t[1], valid=t[2], element=element)

    async def _pixel_level(self, t, element: str, lat: float, lon: float) -> int:
        x, y, px, py = tile_pixel(lat, lon, KIKIKURU_ZOOM)
        url = self._url(t, element) + f"{KIKIKURU_ZOOM}/{x}/{y}.png"
        data = await async_get_tile(self.hass, url, self._fetch_tile)
        if data is None:
            raise UpdateFailed(f"{element} tile missing")
        rgba = await self.hass.async_add_executor_job(_read_pixel, data, px, py)
        level = classify(rgba, RISK_COLORS)
        if level is None:
            if rgba[:3] not in self._warned_colors:
                self._warned_colors.add(rgba[:3])
                _LOGGER.warning("Unknown kikikuru colour %s in %s", rgba, element)
            raise UpdateFailed(f"unknown colour in {element}")
        return level

    async def _flood_level(self, t, lat: float, lon: float) -> int:
        z = KIKIKURU_ZOOM
        lines: list[tuple[int, list[tuple[float, float]]]] = []
        for i, (x, y) in enumerate(tiles_for_radius(lat, lon, self.radius_km, z)):
            url = self._url(t, "flood") + f"{z}/{x}/{y}.pbf"
            data = await async_get_tile(self.hass, url, self._fetch_tile)
            if data is None:
                if i == 0:
                    raise UpdateFailed("flood tile missing")
                continue  # outside JMA's coverage (sea)
            feats = await self.hass.async_add_executor_job(decode_mvt, data, "flood")
            for props, parts in feats:
                level = _feature_level(props)
                if level is None:
                    continue
                for part in parts:
                    lines.append((level, [tile_xy_to_latlon(z, x, y, u, v) for u, v in part]))
        return max_level_near(lines, lat, lon, self.radius_km)

    async def _river(self, t, lat: float, lon: float) -> dict:
        hits: list[tuple[int, str]] = []
        for element in ("designated_river", "designated_river_nation"):
            lines = await async_get_river(
                self.hass, self._url(t, element) + "data.geojson", self._fetch_json)
            for props, pts in lines:
                level = _feature_level(props)
                if level is not None and line_within(pts, lat, lon, self.radius_km):
                    hits.append((level, str(props.get("fcstAreaNameJP") or "")))
        level = max((lv for lv, _ in hits), default=0)
        areas: list[str] = []
        for _lv, name in sorted(hits, key=lambda h: -h[0]):
            if name and name not in areas:
                areas.append(name)
        return {"level": level, "areas": areas}

    async def _element(self, element: str, t, lat: float, lon: float) -> dict:
        if element in ("land", "inund"):
            return {"level": await self._pixel_level(t, element, lat, lon)}
        if element == "flood":
            return {"level": await self._flood_level(t, lat, lon)}
        return await self._river(t, lat, lon)

    async def _update(self) -> dict[str, Any]:
        (lat, lon), self._source = await self._nowcast.async_location()
        t = risk_time(await async_get_fresh(
            self.hass, KIKIKURU_TIMES_URL, self._fetch_json, self._times_ttl))
        if t is None:
            raise UpdateFailed("no latest kikikuru time")
        new_base = t[0] != self._base
        self._base = t[0]
        self._basetime = parse_time(t[0])
        emit_ok = not self._first
        stale = self._now() - self._basetime > timedelta(minutes=KIKIKURU_MAX_AGE_MINUTES)
        for el in _KIKIKURU_ELEMENTS:
            if stale:
                self._result[el] = self._unknown(el)
                continue
            if not new_base and self._result[el]["level"] is not None:
                continue
            try:
                self._result[el] = await self._element(el, t, lat, lon)
                failed = False
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("kikikuru %s failed: %s", el, _err_text(err))
                self._result[el] = self._unknown(el)
                failed = True
            level = self._result[el]["level"]
            prev = self._prev_level[el]
            if (emit_ok and not self._el_failed[el] and level is not None and prev is not None
                    and level != prev):
                self._fire(el, level, prev)
            self._el_failed[el] = failed
            self._prev_level[el] = level
        if stale:
            self._prev_level = {el: None for el in _KIKIKURU_ELEMENTS}
        self._first = False
        return {"location_source": self._source, "basetime": self._basetime,
                **{el: dict(self._result[el]) for el in _KIKIKURU_ELEMENTS}}

    def _fire(self, element: str, level: int, previous: int) -> None:
        data = {
            "class20_code": self._class20_code,
            "area_name": self._area_name,
            "element": element,
            "level": level,
            "previous": previous,
            "direction": "up" if level > previous else "down",
            "label": level_label(element, level),
            "alert_level": alert_level(element, level),
            "basetime": self._basetime.isoformat() if self._basetime else None,
        }
        if element == "river":
            data["areas"] = list(self._result["river"]["areas"])
        self._queue_event(EVENT_KIKIKURU, data)


class JmaTextCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとの文章の気象情報（府県・地方の気象解説情報、府県気象防災速報、潮位）。新しい報で jma_weather_text を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class10_code: str,
        class20_code: str,
        area_name: str = "",
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("text", log_id),
            update_interval=timedelta(seconds=TEXT_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._office_code = office_code
        self._class10_code = class10_code
        self._class20_code = class20_code
        self._area_name = area_name
        self._center: str | None = None
        self._center_known = False
        self._seen: set[str] = set()
        self._suppressed: set[str] = set()  # appeared while events were suppressed
        self._bodies: dict[str, dict] = {}
        self._gave_up: set[str] = set()  # bodies we stopped trying to fetch
        self._body_max_tries = TEXT_BODY_MAX_TRIES
        self._body_failures = FailureLog(_LOGGER, warn_after=3, give_up_after=self._body_max_tries)
        self._first = True
        self._failed = False
        self._index_ttl = TEXT_INDEX_TTL

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            data = await self._update()
        except Exception as err:  # noqa: BLE001
            self._failed = True
            raise UpdateFailed(f"JMA text info fetch failed: {_err_text(err)}") from None
        self._failed = False
        self._first = False
        return data

    async def _update(self) -> dict[str, Any]:
        area = await async_get_table(self.hass, AREA_URL, self._fetch_json)
        if not self._center_known:
            self._center = center_of(area, self._office_code)
            self._center_known = True
        index = await async_get_fresh(self.hass, TEXT_INDEX_URL, self._fetch_json, self._index_ttl)
        if not isinstance(index, list):
            raise UpdateFailed("text info index is not a list")
        rows = select_rows(index, self._office_code, self._center)
        emit = not self._first and not self._failed
        names = {r["jsonName"] for r in rows if r.get("jsonName")}
        new = sorted((r for r in rows if r.get("jsonName") and r["jsonName"] not in self._seen),
                     key=lambda r: r.get("reportDatetime") or "")
        if not emit:
            # never fires: mark seen and suppressed before any fetch, without bodies
            for row in new:
                self._suppressed.add(row["jsonName"])
                self._seen.add(row["jsonName"])
        else:
            await self._ensure_bodies(new, area)
            for row in new:
                name = row["jsonName"]
                if name in self._gave_up:
                    continue  # already marked seen and suppressed
                body = self._bodies.get(name)
                if body is None:
                    continue  # retried next time
                self._seen.add(name)
                if name not in self._suppressed:
                    self._fire(row, body)
        # forget reports that left the index (an empty index is treated as a glitch, not as "all gone")
        if index:
            self._seen &= names
            self._suppressed &= names
            self._gave_up &= names
            self._bodies = {k: v for k, v in self._bodies.items() if k in names}
            self._body_failures.prune(names)
        # bodies for the rows shown (new rows that failed above are retried once per cycle there)
        now = self._now()
        shown = [latest_report(rows, kind, now, TEXT_LATEST_HOURS) for kind in ("pref", "region")]
        senjo = senjo_active(rows, self._class10_code, now)
        shown.append(senjo["row"] if senjo else None)
        await self._ensure_bodies([r for r in shown if r is not None and r["jsonName"] in self._seen], area)
        data: dict[str, Any] = {}
        for kind, row in zip(("pref", "region"), shown):
            if row is None:
                data[kind] = None
                continue
            body = self._bodies.get(row["jsonName"]) or {
                "title": row.get("headTitle", ""), "headline": "", "tags": row_tags(row), "areas": [],
                "report_datetime": row.get("reportDatetime", ""), "info_type": row.get("infoType", ""),
                "serial": str(row.get("serial", "")), "event_id": row.get("eventId", ""),
                "summary": "", "advice": "", "notes": "", "last_issue": False}
            data[kind] = {**body, "row": row}
        s = senjo
        if s is None:
            data["senjo"] = {"active": False, "headline": None, "report_datetime": None, "kind": None, "until": None}
        else:
            body = self._bodies.get(s["row"].get("jsonName")) or {}
            data["senjo"] = {"active": True, "headline": body.get("headline", ""),
                             "report_datetime": s["row"].get("reportDatetime"),
                             "kind": " ".join(row_tags(s["row"])), "until": s["until"]}
        return data

    async def _fetch_body(self, row: dict, area) -> dict | None:
        """行の本文を取る。候補の名前を順に試し、どれも取れなければ None。"""
        for cand in body_names(row, area):
            try:
                return parse_text_xml(await self._fetch_text(TEXT_BODY_URL.format(name=cand)))
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("text info body %s failed: %s", row.get("header"), type(err).__name__)
        return None

    async def _ensure_bodies(self, rows: list[dict], area) -> None:
        """足りない本文を並べて取る。1 行ずつ失敗を数え、上限であきらめる（あきらめた行は流さない）。"""
        todo = [r for r in rows if r["jsonName"] not in self._bodies and r["jsonName"] not in self._gave_up]
        if not todo:
            return
        results = await asyncio.gather(*(self._fetch_body(r, area) for r in todo), return_exceptions=True)
        for row, body in zip(todo, results):
            name = row["jsonName"]
            if isinstance(body, dict):
                self._bodies[name] = body
                self._body_failures.ok(name)
            elif self._body_failures.failed(name, f"文章の気象情報の本文 {name}"):
                self._gave_up.add(name)
                self._seen.add(name)
                self._suppressed.add(name)

    def _fire(self, row: dict, body: dict) -> None:
        payload = {
            "class20_code": self._class20_code,
            "area_name": self._area_name,
            "kind": row["kind"],
            "title": body.get("title") or row.get("headTitle", ""),
            "headline": body.get("headline", ""),
            "tags": list(body.get("tags") or row_tags(row)),
            "areas": list(body.get("areas") or []),
            "info_type": body.get("info_type") or row.get("infoType", ""),
            "serial": body.get("serial") or str(row.get("serial", "")),
            "event_id": body.get("event_id") or row.get("eventId", ""),
            "report_datetime": body.get("report_datetime") or row.get("reportDatetime", ""),
        }
        if row["kind"] == "sokuho":
            codes = {a.get("code") for a in row.get("areaTag") or []}
            codes |= {c.get("class10Code") for c in row.get("senjouChokuzen") or []}
            payload["targets_location"] = self._class10_code in codes
        self._queue_event(EVENT_TEXT, payload)


def _feed_time(s: str) -> dt.datetime | None:
    """Atom の updated（UTC の Z 付き）を時刻に。"""
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


async def _shared_report(hass: HomeAssistant, url: str, fetch_text, parse) -> dict:
    """報の本文を取り、executor で解析して、地点の間で共有する（報は変わらない）。"""
    async def fetch(u: str) -> dict:
        text = await fetch_text(u)
        return await hass.async_add_executor_job(parse, text)

    return await async_get_table(hass, url, fetch)


async def _feed_entries(
    hass: HomeAssistant, session, url: str, ttl: float, fetch_text=None
) -> list[dict]:
    """Atom フィードを取って解析した項の一覧を、地点・種類の間で ttl 秒共有する。

    返した一覧は共有なので書き換えない。失敗は置かない。fetch_text は各コーディネーターの取得（試験で差し替える）。
    """
    async def default_fetch(u: str) -> str:
        async with session.get(u, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            resp.raise_for_status()
            return await resp.text()

    get_text = fetch_text or default_fetch

    async def fetch(key: str) -> list[dict]:
        text = await get_text(key.split("#", 1)[0])
        return await hass.async_add_executor_job(parse_feed, text)

    return await async_get_fresh(hass, url + "#entries", fetch, ttl)




class JmaTyphoonCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとの台風（暴風域に入る確率・最も近い台風・暴風域）。変化で jma_weather_typhoon を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        class10_code: str,
        class20_code: str,
        area_name: str,
        nowcast: JmaNowcastCoordinator,
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("typhoon", log_id),
            update_interval=timedelta(seconds=TYPHOON_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._class10_code = class10_code
        self._class20_code = class20_code
        self._area_name = area_name
        self._nowcast = nowcast
        self._class15: str | None = None
        self._class15_known = False
        self._feed_ttl = FEED_TTL
        self._first = True
        self._failed = False
        self._known: dict[str, bool] = {}  # event_id -> was a typhoon (TS+) when last seen
        self._eta: dict[str, bool] = {}  # event_id -> warning area covered the point
        self._storm: bool | None = None
        self._suppressed: set[str] = set()  # report URLs seen while events were suppressed
        self._prob_max_age = timedelta(hours=TYPHOON_PROB_MAX_AGE_H)
        self._report_re = TYPHOON_REPORT_RE
        self._fetch_failures = FailureLog(_LOGGER, warn_after=FETCH_WARN_AFTER, give_up_after=None)

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            data = await self._update()
        except Exception as err:  # noqa: BLE001
            self._failed = True
            raise UpdateFailed(f"JMA typhoon fetch failed: {_err_text(err)}") from None
        self._failed = False
        self._first = False
        return data

    async def _parsed(self, url: str, parse) -> dict | None:
        """報の本文を解析して地点の間で共有する（報は変わらない）。失敗はその報だけ飛ばす。

        解析の失敗は永続とみなし、2 回で bad_reports に入れて取らない。取得の失敗は次の回に取り直し、3 回続けば警告する。
        """
        if is_bad_report(self.hass, url):
            return None
        name = url.rsplit("/", 1)[-1]
        try:
            v = await _shared_report(self.hass, url, self._fetch_text, parse)
        except (*FETCH_ERRORS, *FETCH_LIKE_ERRORS) as err:
            _LOGGER.debug("typhoon report %s failed: %s", name, type(err).__name__)
            self._fetch_failures.failed(url, name)
            return None
        except PARSE_ERRORS as err:
            _LOGGER.debug("typhoon report %s unparsable: %s", name, type(err).__name__)
            note_parse_failure(self.hass, _LOGGER, url, name, self._now().timestamp())
            return None
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("typhoon report %s failed: %s", name, type(err).__name__)
            return None
        self._fetch_failures.ok(url)
        note_parse_ok(self.hass, url)
        return v

    def _prob_fresh(self, v: dict, now: dt.datetime) -> bool:
        """確率の報の本文の発表時刻が古すぎる・読めないなら False。"""
        t = _feed_time(v.get("report_datetime") or "")
        return t is not None and t.tzinfo is not None and t >= now - self._prob_max_age

    async def _codes(self) -> list[str]:
        if not self._class15_known:
            try:
                area = await async_get_table(self.hass, AREA_URL, self._fetch_json)
                self._class15 = resolve_class15(area, self._class20_code)
                self._class15_known = True
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("area table for typhoon failed: %s", type(err).__name__)
        return [c for c in (self._class15, self._class10_code) if c]

    async def _update(self) -> dict[str, Any]:
        now = self._now()
        oldest = now - timedelta(hours=TYPHOON_MAX_AGE_H)
        entries: dict[str, dict] = {}
        for feed_url in TYPHOON_FEED_URLS:
            for e in await _feed_entries(self.hass, self._session, feed_url, self._feed_ttl, self._fetch_text):
                if not TYPHOON_PRODUCT_RE.match(e["product"]) and e["product"] != PRODUCT_TYPHOON_PROB:
                    continue
                t = _feed_time(e["updated"])
                if t is not None and t < oldest:  # an older report means the typhoon has ended anyway
                    continue
                entries[e["url"]] = e
        emit = not self._first and not self._failed
        if not emit:  # reports present while events are suppressed never fire later
            self._suppressed |= set(entries)
        self._suppressed &= set(entries)
        self._fetch_failures.prune(set(entries))
        prune_bad_reports(self.hass, set(entries), self._report_re)
        latest: dict[str, dict] = {}
        for url, e in entries.items():
            if e["product"] == PRODUCT_TYPHOON_PROB:
                continue
            tc = await self._parsed(url, parse_vptw)
            if not (tc and tc["event_id"]):
                continue
            # same ReportDateTime in both feeds (a correction): the later Atom `updated` wins
            key = (tc["report_datetime"], e["updated"])
            cur = latest.get(tc["event_id"])
            if cur is None or key > (cur["report_datetime"], cur["updated"]):
                latest[tc["event_id"]] = {**tc, "url": url, "updated": e["updated"]}
        active = {eid: tc for eid, tc in latest.items() if not tc_is_ended(tc, now, TYPHOON_MAX_AGE_H)}
        # probability reports are large: newest first, and stop once every active typhoon has one
        probs: dict[str, dict] = {}
        prob_entries = sorted((e for e in entries.values() if e["product"] == PRODUCT_TYPHOON_PROB),
                              key=lambda e: e["updated"], reverse=True)
        for e in prob_entries:
            if set(active) <= set(probs):
                break
            v = await self._parsed(e["url"], parse_vpta)
            if v and v["event_id"] and v["event_id"] not in probs and self._prob_fresh(v, now):
                probs[v["event_id"]] = v

        try:
            point, _src = await self._nowcast.async_location()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("typhoon location unavailable: %s", type(err).__name__)
            point = None

        typhoons: list[dict] = []
        for eid, tc in sorted(active.items()):
            t = dict(tc)
            d = None if point is None else tc_distance_km(tc, point)
            t["distance_km"] = None if d is None else round(d, 1)
            t["in_storm"] = None if point is None else tc_in_storm(tc, point)
            t["eta"] = None if point is None else warning_area_eta(tc, point)
            typhoons.append(t)

        codes = await self._codes()
        by_typhoon: dict[str, dict] = {}
        prob_dt = ""
        for eid in active:
            v = probs.get(eid)
            p = prob_for(v, codes) if v else None
            if p is not None:
                by_typhoon[eid] = p
                prob_dt = max(prob_dt, v["report_datetime"])

        located = [t for t in typhoons if t["distance_km"] is not None]
        nearest = min(located, key=lambda t: t["distance_km"]) if located else None
        in_storm = None if point is None else any(t["in_storm"] for t in typhoons)

        self._events(typhoons, in_storm, nearest)
        return {
            "typhoons": typhoons,
            "nearest": nearest,
            "prob_24h": max((p["24h"] for p in by_typhoon.values()), default=0),
            "prob_5d": max((p["5d"] for p in by_typhoon.values()), default=0),
            "prob_by_typhoon": by_typhoon,
            "prob_report_datetime": prob_dt or None,
            "in_storm": in_storm,
        }

    def _events(self, typhoons: list[dict], in_storm: bool | None, nearest: dict | None) -> None:
        emit = not self._first and not self._failed
        for t in typhoons:
            eid = t["event_id"]
            typ = is_typhoon(t)
            fire = emit and t.get("url") not in self._suppressed
            if fire and typ and self._known.get(eid) is not True:
                self._fire("formed", t)
            self._known[eid] = typ
            covered = t["eta"] is not None
            if t["in_storm"] is not None:  # location known
                if fire and covered and not self._eta.get(eid, False):
                    self._fire("warning_area", t, eta=t["eta"].isoformat())
                self._eta[eid] = covered
        if in_storm is not None:
            if emit and self._storm is not None and in_storm != self._storm:
                t = next((x for x in typhoons if x["in_storm"]), None) or nearest
                self._fire("storm_entered" if in_storm else "storm_left", t)
            self._storm = in_storm

    def _fire(self, kind: str, tc: dict | None, **extra) -> None:
        tc = tc or {}
        payload = {
            "class20_code": self._class20_code,
            "area_name": self._area_name,
            "kind": kind,
            "event_id": tc.get("event_id"),
            "number": tc.get("number"),
            "name": tc.get("name"),
            "report_datetime": tc.get("report_datetime"),
            "distance_km": tc.get("distance_km"),
            **extra,
        }
        self._queue_event(EVENT_TYPHOON, payload)


_VOLCANO_PARSERS = {
    "VFVO50": parse_vfvo50, "VFVO53": parse_ash, "VFVO54": parse_ash, "VFVO55": parse_ash,
    "VFVO56": parse_vfvo56, "VFVO70": parse_vfvo70,
}


class JmaVolcanoCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとの火山（噴火警戒レベル・降灰）。噴火警報・噴火速報・降灰で jma_weather_volcano を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        class20_code: str,
        area_name: str,
        nowcast: JmaNowcastCoordinator,
        volcanoes: list[str] | None = None,
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("volcano", log_id),
            update_interval=timedelta(seconds=VOLCANO_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._class20_code = class20_code
        self._area_name = area_name
        self._nowcast = nowcast
        self._selected = set(volcanoes or [])  # empty: target and nearby volcanoes (auto)
        self._ttl = VOLCANO_TTL
        self._feed_ttl = FEED_TTL
        self._first = True
        self._failed = False
        self._seen: set[str] = set()
        self._eruptions: set[str] = set()  # EventIDs of eruption flashes fired here
        self._list_warned = False
        self._report_re = VOLCANO_REPORT_RE
        self._fetch_failures = FailureLog(_LOGGER, warn_after=FETCH_WARN_AFTER, give_up_after=None)

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_json(self, url: str) -> Any:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            data = await self._update()
        except Exception as err:  # noqa: BLE001
            self._failed = True
            raise UpdateFailed(f"JMA volcano fetch failed: {_err_text(err)}") from None
        self._failed = False
        self._first = False
        return data

    async def _parsed(self, url: str, parse) -> dict | None:
        """報の本文を解析して地点の間で共有する。失敗はその報だけ飛ばす。

        解析の失敗は永続とみなし、2 回で bad_reports に入れて取らない。取得の失敗は次の回に取り直し、3 回続けば警告する。
        """
        if is_bad_report(self.hass, url):
            return None
        name = url.rsplit("/", 1)[-1]
        try:
            v = await _shared_report(self.hass, url, self._fetch_text, parse)
        except (*FETCH_ERRORS, *FETCH_LIKE_ERRORS) as err:
            _LOGGER.debug("volcano report %s failed: %s", name, type(err).__name__)
            self._fetch_failures.failed(url, name)
            return None
        except PARSE_ERRORS as err:
            _LOGGER.debug("volcano report %s unparsable: %s", name, type(err).__name__)
            note_parse_failure(self.hass, _LOGGER, url, name, self._now().timestamp())
            return None
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("volcano report %s failed: %s", name, type(err).__name__)
            return None
        self._fetch_failures.ok(url)
        note_parse_ok(self.hass, url)
        return v

    async def _points(self) -> dict:
        try:
            return volcano_points(await async_get_table(self.hass, VOLCANO_LIST_URL, self._fetch_json))
        except Exception as err:  # noqa: BLE001
            if not self._list_warned:
                self._list_warned = True
                _LOGGER.warning("Volcano list unavailable, nearby volcanoes are not used: %s", type(err).__name__)
            return {}

    async def _update(self) -> dict[str, Any]:
        warn = await async_get_fresh(self.hass, VOLCANO_WARNING_URL, self._fetch_json, self._ttl)
        if not isinstance(warn, list):
            raise UpdateFailed("volcano warning.json is not a list")
        now = self._now()
        oldest = now - timedelta(hours=VOLCANO_RECENT_H)
        entries = []
        feed = await _feed_entries(self.hass, self._session, VOLCANO_FEED_URL, self._feed_ttl, self._fetch_text)
        live = {e["url"] for e in feed}
        self._fetch_failures.prune(live)
        prune_bad_reports(self.hass, live, self._report_re)
        for e in feed:
            if e["product"] not in VOLCANO_PRODUCTS:
                continue
            t = _feed_time(e["updated"])
            # only the ash warning is a lasting state; older forecasts, warnings and flashes no longer matter
            if e["product"] != "VFVO70" and t is not None and t < oldest:
                continue
            entries.append(e)
        points = await self._points()
        try:
            point, _src = await self._nowcast.async_location()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("volcano location unavailable: %s", type(err).__name__)
            point = None
        levels = levels_for(warn, self._class20_code, point, points, VOLCANO_NEAR_KM,
                            selected=self._selected or None)

        def near(code: str) -> bool:
            if self._selected:
                return code in self._selected
            return point is not None and code in points and gc_km(point, points[code][1]) <= VOLCANO_NEAR_KM

        emit = not self._first and not self._failed
        city = self._class20_code
        ash_reports: dict[tuple[str, str], dict] = {}
        warn70: dict | None = None
        for e in entries:
            if not emit:  # reports present while events are suppressed never fire later
                self._seen.add(e["url"])
            r = await self._parsed(e["url"], _VOLCANO_PARSERS[e["product"]])
            if r is None:
                continue  # retried next time
            product = e["product"]
            if product in ("VFVO53", "VFVO54", "VFVO55"):
                # a newer flash/detailed forecast for the same volcano replaces the older one
                key = (r["volcano_code"], "定時" if r["kind"] == "定時" else "flash")
                # same ReportDateTime (a correction): the later Atom updated wins
                stamp = (r["report_datetime"], e["updated"])
                if key not in ash_reports or stamp > ash_reports[key][0]:
                    ash_reports[key] = (stamp, r)
            elif product == "VFVO70" and city in r["by_city"]:
                stamp = (r["report_datetime"], e["updated"])
                if warn70 is None or stamp > warn70["stamp"]:
                    warn70 = {**r["by_city"][city], "report_datetime": r["report_datetime"], "stamp": stamp}
            if e["url"] in self._seen:
                continue
            self._seen.add(e["url"])
            if emit:
                self._maybe_fire(product, r, near)
        if entries:
            self._seen &= {e["url"] for e in entries}

        heavy: dict | None = None
        amount: dict | None = None
        for _stamp, r in ash_reports.values():
            c = r["by_city"].get(city)
            if not c:
                continue
            cand = {"amount": c["name"], "code": c["code"], "volcano": r["volcano"],
                    "until": c["until"], "source": "forecast"}
            if c["until"] is not None and c["until"] > now and (amount is None or ash_rank(c["code"]) > ash_rank(amount["code"])):
                amount = cand
            hf, hu = c.get("heavy_from"), c.get("heavy_until")
            if hu is not None and hu > now and (hf is None or hf <= now):
                if heavy is None or ash_rank(c["code"]) > ash_rank(heavy["code"]):
                    heavy = {**cand, "until": hu}

        ash = None
        if warn70 and warn70["active"]:
            ash = {"amount": warn70["name"], "volcano": "", "until": None, "source": "warning"}
            ashfall = True
        elif heavy is not None:
            ash, ashfall = {k: v for k, v in heavy.items() if k != "code"}, True
        else:
            ashfall = False
            if amount is not None:
                ash = {k: v for k, v in amount.items() if k != "code"}
        watched = watched_volcanoes(levels["volcanoes"], points, point, VOLCANO_NEAR_KM,
                                    selected=self._selected or None)
        return {**levels, "ashfall": ashfall, "ash": ash, "watched": watched,
                "mode": "selected" if self._selected else "auto"}

    def _maybe_fire(self, product: str, r: dict, near) -> None:
        city = self._class20_code
        if product == "VFVO50":
            if r["sea"] or city in r["sea_cities"]:
                return  # surrounding-sea warning (Kind 3x, or this city's own item is 03); land cities still fire
            if city in r["cities"] or near(r["volcano_code"]):
                self._fire("warning", r, level=r["level"], last_level=r["last_level"], condition=r["condition"])
        elif product == "VFVO56":
            if r["info_type"] == "取消":
                if r["event_id"] in self._eruptions:
                    self._fire("eruption", r)
            elif city in r["cities"] or near(r["volcano_code"]):
                self._eruptions.add(r["event_id"])
                self._fire("eruption", r)
        elif product in ("VFVO54", "VFVO55"):
            c = r["by_city"].get(city)
            if c:
                self._fire("ashfall", r, amount=c["name"])
        elif product == "VFVO70":
            c = r["by_city"].get(city)
            if c and c["active"]:
                self._fire("ashfall", r, amount=c["name"])

    def _fire(self, kind: str, r: dict, **extra) -> None:
        payload = {
            "class20_code": self._class20_code,
            "area_name": self._area_name,
            "kind": kind,
            "volcano": r.get("volcano", ""),
            "volcano_code": r.get("volcano_code", ""),
            "info_type": r.get("info_type", ""),
            "report_datetime": r.get("report_datetime", ""),
            "headline": r.get("headline", ""),
            **extra,
        }
        self._queue_event(EVENT_VOLCANO, payload)


_VXKO = re.compile(r"^VXKO\d\d$")


class JmaKozuiCoordinator(_EventsAfterUpdate, DataUpdateCoordinator[dict[str, Any]]):
    """地点ごとの指定河川洪水予報（VXKO）。府県で受けるか、選んだ川だけ受ける。新しい電文で jma_weather_kozui を流す。"""

    def __init__(
        self,
        hass: HomeAssistant,
        session,
        office_code: str,
        class20_code: str,
        area_name: str,
        rivers: list[str],
        log_id: str = "",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=_coordinator_name("kozui", log_id),
            update_interval=timedelta(seconds=KOZUI_SCAN_INTERVAL),
        )
        self._pending_events: list[tuple[str, dict]] = []
        self._session = session
        self._office_code = office_code
        self._class20_code = class20_code
        self._area_name = area_name
        self._rivers = list(rivers or [])
        self._feed_ttl = FEED_TTL
        self._short_span_h = KOZUI_SHORT_SPAN_H
        self._first = True
        self._failed = False
        self._seen: dict[str, dt.datetime] = {}  # url -> feed time (pruned by age, not by feed)
        self._state: dict[str, dict] = {}  # river code -> {"r": newest report, "t": feed time, "level"}
        self._cached: dict[str, dt.datetime] = {}  # body urls this location put in the shared cache
        self._last_ok: dt.datetime | None = None
        self._names: dict[str, str] | None = None

    def _now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))  # JST

    async def _fetch_text(self, url: str) -> str:
        async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def _entries(self, url: str) -> list[dict]:
        """フィードの解析済みの項（防災・台風・火山と共有）。"""
        return await _feed_entries(self.hass, self._session, url, self._feed_ttl, self._fetch_text)

    async def _async_update_data(self) -> dict[str, Any]:
        self._pending_events = []
        try:
            data = await self._update()
        except Exception as err:  # noqa: BLE001
            self._failed = True
            raise UpdateFailed(f"JMA kozui fetch failed: {_err_text(err)}") from None
        self._failed = False
        self._first = False
        return data

    async def _parsed(self, url: str) -> dict | None:
        try:
            return await _shared_report(self.hass, url, self._fetch_text, parse_vxko)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("kozui report %s failed: %s", url.rsplit("/", 1)[-1], type(err).__name__)
            return None

    def _target(self, r: dict) -> bool:
        if self._rivers:
            return r["river_code"] in self._rivers
        return self._office_code in r["offices"]

    def _orphan_cancel(self, r: dict, known: set[str]) -> bool:
        """府県の欄の無い取消でも、すでに追っている川のものなら対象にする（府県で受ける場合だけ）。"""
        return (not self._rivers and r["info_type"] == "取消" and not r["offices"]
                and r["river_code"] in known)

    async def _update(self) -> dict[str, Any]:
        if self._names is None:
            self._names = await self.hass.async_add_executor_job(load_rivers)
        now = self._now()
        short = await self._entries(KOZUI_FEED_URL)
        times = [t for t in (_feed_time(e["updated"]) for e in short) if t is not None]
        if times:
            gap = self._last_ok is not None and min(times) > self._last_ok
        else:  # empty short feed: only a gap once the last success is old
            gap = self._last_ok is not None and now - self._last_ok > timedelta(hours=self._short_span_h)
        entries = short
        if self._first or self._failed or gap:
            merged = {e["url"]: e for e in await self._entries(KOZUI_FEED_LONG_URL)}
            merged.update({e["url"]: e for e in short})
            entries = list(merged.values())
        oldest = now - timedelta(hours=KOZUI_MAX_AGE_H)
        items: list[tuple[dict, dt.datetime]] = []
        for e in entries:
            if not _VXKO.match(e["product"]):
                continue
            t = _feed_time(e["updated"])
            if t is None or t < oldest:
                continue
            items.append((e, t))
        items.sort(key=lambda i: i[1], reverse=True)

        emit = not self._first and not self._failed
        if not emit:  # reports present while events are suppressed never fire later
            for e, t in items:
                self._seen[e["url"]] = t
        sem = asyncio.Semaphore(KOZUI_PARALLEL)

        async def one(url: str) -> dict | None:
            async with sem:
                return await self._parsed(url)

        results = await asyncio.gather(*(one(e["url"]) for e, _t in items))
        for e, t in items:
            self._cached[e["url"]] = t
        parsed = [(r, e["url"], t) for (e, t), r in zip(items, results) if r is not None]  # failures are retried
        targets = [x for x in parsed if self._target(x[0])]
        # river state lives across runs (the short feed holds only ~10 h) and ages out after the window
        self._state = {c: s for c, s in self._state.items() if s["t"] >= oldest}
        # a cancellation without a prefecture block matches a river already tracked (or targeted in this batch)
        known = set(self._state) | {x[0]["river_code"] for x in targets}
        targets += [x for x in parsed if not self._target(x[0]) and self._orphan_cancel(x[0], known)]
        for r, url, t in sorted(targets, key=lambda x: (x[0]["report_datetime"], x[0]["serial"], x[2])):
            code = r["river_code"]
            cur = self._state.get(code)
            previous = cur["level"] if cur else 0
            level = 0 if r["info_type"] == "取消" else r["level"]
            # on a tie the later feed entry (a correction) wins: it is sorted after the original
            stale = cur is not None and newer(cur["r"], r)
            if not stale:
                self._state[code] = {"r": r, "t": t, "level": level}
            if url in self._seen:
                continue
            self._seen[url] = t
            if stale:  # an older bulletin fetched late must not fire after a newer one
                _LOGGER.debug("kozui: stale report %s skipped", url.rsplit("/", 1)[-1])
            elif emit:
                self._fire(r, level, previous)
        self._seen = {u: t for u, t in self._seen.items() if t >= oldest}
        old = [u for u, t in self._cached.items() if t < oldest]
        if old:
            store = self.hass.data.get(DOMAIN, {}).get("tables", {})
            locks = self.hass.data.get(DOMAIN, {}).get("table_locks", {})
            for u in old:
                self._cached.pop(u, None)
                store.pop(u, None)
                locks.pop(u, None)
        self._last_ok = now
        latest = {c: s["r"] for c, s in self._state.items() if s["level"] >= 2}

        rivers = [
            {
                "code": r["river_code"],
                "name": r["river_name"] or self._names.get(r["river_code"], ""),
                "level": r["level"],
                "kind": r["kind"],
                "condition": r["condition"],
                "headline": r["headline"],
                "report_datetime": r["report_datetime"].isoformat(),
            }
            for r in latest.values()
        ]
        rivers.sort(key=lambda x: (-x["level"], x["name"]))
        return {
            "level": max((x["level"] for x in rivers), default=0),
            "rivers": rivers,
            "mode": "selected" if self._rivers else "prefecture",
            "watched": [self._names.get(c, c) for c in self._rivers],
        }

    def _fire(self, r: dict, level: int, previous: int) -> None:
        direction = "up" if level > previous else "down" if level < previous else "same"
        self._queue_event(EVENT_KOZUI, {
            "class20_code": self._class20_code,
            "area_name": self._area_name,
            "river_code": r["river_code"],
            "river_name": r["river_name"] or (self._names or {}).get(r["river_code"], ""),
            "level": level,
            "previous": previous,
            "direction": direction,
            "kind": r["kind"],
            "kind_code": r["kind_code"],
            "condition": r["condition"],
            "info_type": r["info_type"],
            "headline": r["headline"],
            "report_datetime": r["report_datetime"].isoformat(),
            "mode": "selected" if self._rivers else "prefecture",
        })
