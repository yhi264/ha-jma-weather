"""The JMA Weather integration."""
from __future__ import annotations

from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .kozui_parse import load_rivers
from .const import (
    AMEDAS_AUTO, CONF_AMEDAS_STATION, CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20,
    CONF_KIKIKURU_RADIUS, CONF_NOWCAST_CUSTOM, CONF_NOWCAST_LOCATION, CONF_NOWCAST_THRESHOLD, CONF_OFFICE,
    DEFAULT_KIKIKURU_RADIUS,
    CONF_KOZUI_RIVERS, CONF_SCAN_INTERVAL, CONF_VOLCANOES, DEFAULT_SCAN_INTERVAL, DOMAIN,
    enabled_features,
)
from .coordinator import (
    JmaAmedasCoordinator, JmaBosaiFeedCoordinator, JmaForecastCoordinator, JmaKikikuruCoordinator,
    JmaKozuiCoordinator,
    JmaNowcastCoordinator, JmaTextCoordinator, JmaTyphoonCoordinator, JmaVolcanoCoordinator,
    JmaWarningCoordinator,
)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.WEATHER]


@dataclass
class JmaRuntimeData:
    """entry.runtime_data に格納する実行時オブジェクト。"""

    warning: JmaWarningCoordinator
    bosai: JmaBosaiFeedCoordinator
    forecast: JmaForecastCoordinator | None
    amedas: JmaAmedasCoordinator | None
    nowcast: JmaNowcastCoordinator
    kikikuru: JmaKikikuruCoordinator | None
    text: JmaTextCoordinator | None
    typhoon: JmaTyphoonCoordinator | None
    volcano: JmaVolcanoCoordinator | None
    kozui: JmaKozuiCoordinator | None
    features: set[str] = field(default_factory=set)
    unique_ids: set[str] = field(default_factory=set)  # entities created in this setup
    platforms_ready: set[str] = field(default_factory=set)  # platforms whose setup finished


type JmaConfigEntry = ConfigEntry[JmaRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: JmaConfigEntry) -> bool:
    """config entry をセットアップする。"""
    session = async_get_clientsession(hass)
    feats = enabled_features(entry.options)
    # entry ids are ULIDs: the head is a timestamp, so use the tail to tell entries apart in logs
    log_id = entry.entry_id[-6:]
    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)

    # 共有警報コーディネーター（HAに1つ）
    domain_data = hass.data.setdefault(DOMAIN, {})
    warning = domain_data.get("warning")
    if warning is None:
        warning = JmaWarningCoordinator(hass, session, scan_interval)
        domain_data["warning"] = warning
    warning.register_area(entry.data[CONF_CLASS20], entry.data.get(CONF_AREA_NAME, ""))
    await warning.async_refresh()

    # 防災(bosai)は地点ごと（office単位）
    bosai = JmaBosaiFeedCoordinator(
        hass,
        session=session,
        office_code=entry.data[CONF_OFFICE],
        class20_code=entry.data[CONF_CLASS20],
        scan_interval=scan_interval,
        log_id=log_id,
        area_name=entry.data.get(CONF_AREA_NAME, ""),
    )
    # bosai フィード(全国版・大)が一時的に落ちても 2a 警報センサーを巻き込まないよう、
    # ブロッキングしない async_refresh を使う（失敗時は bosai センサーが unavailable で自己回復）。
    await bosai.async_refresh()

    # 天気予報（地点ごと）。取得に失敗しても entry は止めない
    forecast = JmaForecastCoordinator(
        hass,
        log_id=log_id,
        session=session,
        office_code=entry.data[CONF_OFFICE],
        class10_code=entry.data.get(CONF_CLASS10, ""),
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
    )
    if "forecast" in feats:
        await forecast.async_refresh()
        entry.async_on_unload(forecast.async_start_ticks())

    # アメダス（地点ごと）。取得に失敗しても entry は止めない
    amedas = JmaAmedasCoordinator(
        hass,
        log_id=log_id,
        session=session,
        office_code=entry.data[CONF_OFFICE],
        class10_code=entry.data.get(CONF_CLASS10, ""),
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
        station=entry.options.get(CONF_AMEDAS_STATION, AMEDAS_AUTO),
    )
    if "amedas" in feats:
        await amedas.async_refresh()

    # ナウキャスト（地点ごと）。取得に失敗しても entry は止めない
    loc = entry.options.get(CONF_NOWCAST_LOCATION) if entry.options.get(CONF_NOWCAST_CUSTOM) else None
    nowcast = JmaNowcastCoordinator(
        hass,
        log_id=log_id,
        session=session,
        office_code=entry.data[CONF_OFFICE],
        class10_code=entry.data.get(CONF_CLASS10, ""),
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
        station=entry.options.get(CONF_AMEDAS_STATION, AMEDAS_AUTO),
        location=(loc["latitude"], loc["longitude"]) if loc else None,
        threshold=0.0 if entry.options.get(CONF_NOWCAST_THRESHOLD) == "0" else 1.0,
    )
    if "nowcast" in feats:
        await nowcast.async_refresh()

    # キキクル（地点ごと、ナウキャストの座標）。取得に失敗しても entry は止めない
    kikikuru = JmaKikikuruCoordinator(
        hass,
        log_id=log_id,
        session=session,
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
        nowcast=nowcast,
        radius_km=float(entry.options.get(CONF_KIKIKURU_RADIUS, DEFAULT_KIKIKURU_RADIUS)),
    )
    if "kikikuru" in feats:
        await kikikuru.async_refresh()

    # 文章の気象情報（地点ごと）。取得に失敗しても entry は止めない
    text = JmaTextCoordinator(
        hass,
        log_id=log_id,
        session=session,
        office_code=entry.data[CONF_OFFICE],
        class10_code=entry.data.get(CONF_CLASS10, ""),
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
    )
    if "text" in feats:
        await text.async_refresh()

    # 台風（地点ごと、ナウキャストの座標）。取得に失敗しても entry は止めない
    typhoon = JmaTyphoonCoordinator(
        hass,
        log_id=log_id,
        session=session,
        class10_code=entry.data.get(CONF_CLASS10, ""),
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
        nowcast=nowcast,
    )
    if "typhoon" in feats:
        await typhoon.async_refresh()

    # 火山（地点ごと、ナウキャストの座標）。取得に失敗しても entry は止めない
    volcano = JmaVolcanoCoordinator(
        hass,
        log_id=log_id,
        session=session,
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
        nowcast=nowcast,
        volcanoes=list(entry.options.get(CONF_VOLCANOES, [])),
    )
    if "volcano" in feats:
        await volcano.async_refresh()

    # 指定河川洪水予報（府県で受けるか、選んだ川だけ）。取得に失敗しても entry は止めない
    kozui = JmaKozuiCoordinator(
        hass,
        log_id=log_id,
        session=session,
        office_code=entry.data.get(CONF_OFFICE, ""),
        class20_code=entry.data[CONF_CLASS20],
        area_name=entry.data.get(CONF_AREA_NAME, ""),
        rivers=list(entry.options.get(CONF_KOZUI_RIVERS, [])),
    )
    if "kozui" in feats:
        await kozui.async_refresh()
    await hass.async_add_executor_job(load_rivers)  # cached for the watched-rivers sensor

    def on(key: str, c):
        return c if key in feats else None  # an unchosen coordinator is never refreshed or listened to

    # nowcast stays as an object even when unchosen: kikikuru, typhoon and volcano read its location
    entry.runtime_data = JmaRuntimeData(
        warning=warning, bosai=bosai, forecast=on("forecast", forecast), amedas=on("amedas", amedas),
        nowcast=nowcast, kikikuru=on("kikikuru", kikikuru), text=on("text", text),
        typhoon=on("typhoon", typhoon), volcano=on("volcano", volcano), kozui=on("kozui", kozui),
        features=feats,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _prune_entities(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


def _prune_entities(hass: HomeAssistant, entry: JmaConfigEntry) -> None:
    """選ばれていない項目のエンティティを登録から消す（このセットアップで作らなかったもの）。"""
    rt = entry.runtime_data
    if rt.platforms_ready != {str(p) for p in PLATFORMS}:
        # a platform failed to set up: its entities were not counted, so remove nothing
        return
    keep = rt.unique_ids
    reg = er.async_get(hass)
    for e in er.async_entries_for_config_entry(reg, entry.entry_id):
        if e.unique_id not in keep:
            reg.async_remove(e.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: JmaConfigEntry) -> bool:
    """config entry をアンロードする。"""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        warning = hass.data.get(DOMAIN, {}).get("warning")
        if warning is not None:
            warning.unregister_area(entry.data[CONF_CLASS20])
            if not warning.has_areas():
                await warning.async_shutdown()
                hass.data[DOMAIN].pop("warning", None)
                hass.data[DOMAIN].pop("tables", None)
                hass.data[DOMAIN].pop("table_locks", None)
                hass.data[DOMAIN].pop("tiles", None)
                hass.data[DOMAIN].pop("tile_locks", None)
                hass.data[DOMAIN].pop("river", None)
                hass.data[DOMAIN].pop("river_locks", None)
                hass.data[DOMAIN].pop("fresh", None)
                hass.data[DOMAIN].pop("fresh_locks", None)
                hass.data[DOMAIN].pop("bad_reports", None)
                hass.data[DOMAIN].pop("bad_report_counts", None)
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: JmaConfigEntry) -> None:
    """options 変更時にリロード。"""
    await hass.config_entries.async_reload(entry.entry_id)
