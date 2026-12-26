"""アメダス（気象庁の観測）の表と観測の JSON を読む純関数。HA には依存しない。"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

JST = dt.timezone(dt.timedelta(hours=9))

# amedastable.json の elems の桁。2026-12-09 の全観測所の表と観測の有無を突き合わせて決めた
# （桁 3 は風と同じ、桁 4 の 2 は推計の日照、桁 7 は気圧と視程の両方）
ELEMENTS: dict[str, int] = {
    "temp": 0, "precip": 1, "wind": 2, "sun": 4,
    "snow": 5, "humidity": 6, "pressure": 7, "visibility": 7,
}
ELEMENT_NAMES: dict[str, str] = {
    "temp": "気温", "precip": "雨", "wind": "風", "sun": "日照",
    "snow": "積雪", "humidity": "湿度", "pressure": "気圧", "visibility": "視程",
}
ELEMENT_KEYS: dict[str, tuple[str, ...]] = {
    "temp": ("temp", "maxTemp", "minTemp"),
    "precip": ("precipitation10m", "precipitation1h", "precipitation3h", "precipitation24h"),
    "wind": ("wind", "windDirection", "gust", "gustDirection"),
    "sun": ("sun10m", "sun1h"),
    "snow": ("snow",),
    "humidity": ("humidity",),
    "pressure": ("normalPressure", "pressure"),
    "visibility": ("visibility",),
}
FILL_RANGE_KM: dict[str, float] = {e: 20.0 for e in ELEMENTS} | {"pressure": 60.0, "visibility": 60.0}
# 正時の観測にだけ入るキー
HOURLY_KEYS = ("snow", "snow1h", "snow6h", "snow12h", "snow24h", "weather")
_TIME_KEYS = {"maxTemp": "maxTempTime", "minTemp": "minTempTime", "gust": "gustTime"}
_SKIP = {"prefNumber", "observationNumber"}
_DAILY_KEYS = ("maxTemp", "minTemp", "gust", "gustDirection")
_DIRS = (
    "北北東", "北東", "東北東", "東", "東南東", "南東", "南南東", "南",
    "南南西", "南西", "西南西", "西", "西北西", "北西", "北北西", "北",
)


# 正時の観測の天気の番号（気象庁のアメダスのページの表）。30 天気不明・31 欠測は値なしにする
WEATHER_NAMES: dict[int, str] = {
    0: "晴", 1: "曇", 2: "煙霧", 3: "霧", 4: "降水またはしゅう雨性の降水", 5: "霧雨",
    6: "着氷性の霧雨", 7: "雨", 8: "着氷性の雨", 9: "みぞれ", 10: "雪", 11: "凍雨", 12: "霧雪",
    13: "しゅう雨または止み間のある雨", 14: "しゅう雪または止み間のある雪", 15: "ひょう", 16: "雷",
}


def weather_name(code: Any) -> str | None:
    """正時の観測の天気の番号を文字に。表に無い番号・天気不明・欠測は None。"""
    return None if code is None else WEATHER_NAMES.get(int(code))


def station_latlon(info: dict) -> tuple[float, float]:
    """[度, 分] の緯度経度を度に直す。"""
    lat, lon = info["lat"], info["lon"]
    return lat[0] + lat[1] / 60.0, lon[0] + lon[1] / 60.0


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """2 点の大円距離（km）。"""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def has_element(info: dict, element: str) -> bool:
    """表の elems で、その項目を観測しているか。"""
    elems = info.get("elems") or ""
    i = ELEMENTS[element]
    return len(elems) > i and elems[i] != "0"


def default_station(forecast_area: dict, office: str, class10: str) -> str:
    """予報の気温に使う観測所（forecast_area の amedas[0]）。"""
    items = forecast_area.get(office)
    if not items:
        raise ValueError(f"office {office} not in forecast_area")
    item = next((x for x in items if x.get("class10") == class10), None)
    if item is None or not item.get("amedas"):
        raise ValueError(f"class10 {class10} not in forecast_area[{office}]")
    return item["amedas"][0]


def resolve_station(table: dict, forecast_area: dict, office: str, class10: str, station: str) -> str:
    """オプションの観測所。"auto" か表に無い番号なら予報の気温の観測所。"""
    if station == "auto" or station not in table:
        return default_station(forecast_area, office, class10)
    return station


def station_label(info: dict) -> str:
    """一覧の表示（例「久留米 — 気温・雨・風・日照・湿度」）。"""
    names = [ELEMENT_NAMES[e] for e in ELEMENTS if has_element(info, e)]
    return f"{info.get('kjName', '')} — {'・'.join(names)}"


def station_choices(table: dict, pref: str) -> list[tuple[str, str]]:
    """番号の先頭 2 桁が pref の観測所を、読みの順に (番号, 表示) で返す。"""
    codes = sorted((c for c in table if c.startswith(pref)), key=lambda c: table[c].get("knName", ""))
    return [(c, station_label(table[c])) for c in codes]


def fill_candidates(table: dict, station: str, element: str) -> list[tuple[str, float]]:
    """その項目の出どころの候補を (番号, 距離 km) で近い順に。自分が持てば先頭。"""
    out: list[tuple[str, float]] = []
    base = table.get(station)
    if base is None:
        return out
    # 選んだ観測所は表の elems によらず先頭（取れた JSON にキーが無ければ次の候補へ）
    out.append((station, 0.0))
    origin = station_latlon(base)
    limit = FILL_RANGE_KM[element]
    others = []
    for code, info in table.items():
        if code == station or not has_element(info, element):
            continue
        km = distance_km(origin, station_latlon(info))
        if km <= limit:
            others.append((code, round(km, 1)))
    others.sort(key=lambda x: (x[1], x[0]))
    return out + others


def block_name(t: dt.datetime) -> str:
    """観測の JSON の 3 時間の区切りの名前（日本時間 YYYYMMDD_HH）。"""
    j = t.astimezone(JST)
    return f"{j:%Y%m%d}_{(j.hour // 3) * 3:02d}"


def _obs_time(key: str) -> dt.datetime:
    return dt.datetime.strptime(key, "%Y%m%d%H%M%S").replace(tzinfo=JST)


def _utc_time(obs: dt.datetime, hm: Any) -> dt.datetime | None:
    """{hour, minute}（UTC）を、観測の日本時間の日の時刻にする。"""
    if not isinstance(hm, dict) or hm.get("hour") is None or hm.get("minute") is None:
        return None
    minutes = (int(hm["hour"]) * 60 + int(hm["minute"]) + 9 * 60) % (24 * 60)
    day = obs.replace(hour=0, minute=0, second=0, microsecond=0)
    return day + dt.timedelta(minutes=minutes)


def parse_point(raw: dict) -> dict | None:
    """観測所の 3 時間の区切りの JSON から、最新の観測を取り出す。"""
    if not raw:
        return None
    keys = sorted(raw)
    latest_key = keys[-1]
    rec = raw[latest_key]
    obs = _obs_time(latest_key)
    values: dict[str, Any] = {}
    quality: dict[str, int] = {}
    hourly_at = {k: obs for k in HOURLY_KEYS}  # when each hourly value was observed

    def take(k: str, v: Any) -> None:
        if isinstance(v, list) and v:
            values[k] = v[0]
            flag = v[1] if len(v) > 1 else 0
            if flag not in (0, None):
                quality[k] = flag

    for k, v in rec.items():
        if k in _SKIP or k.endswith("Time"):
            continue
        take(k, v)
    for hk in HOURLY_KEYS:
        if values.get(hk) is not None:
            continue
        for k in reversed(keys[:-1]):
            v = raw[k].get(hk)
            if isinstance(v, list) and v and v[0] is not None:
                take(hk, v)
                hourly_at[hk] = _obs_time(k)
                break
    if obs.hour == 0 and obs.minute == 0:
        # 0:00 の観測は前日の 24:00。今日の最高・最低・最大瞬間風速は前日のものなので出さない
        for k in _DAILY_KEYS:
            values.pop(k, None)
            quality.pop(k, None)
        times = {name: None for name in _TIME_KEYS}
    else:
        times = {name: _utc_time(obs, rec.get(tk)) for name, tk in _TIME_KEYS.items()}
    return {"observed_at": obs, "values": values, "quality": quality, "times": times,
            "hourly_at": hourly_at}


def wind_dir(n: int | None) -> tuple[str | None, float | None]:
    """16 方位の番号を (文字, 度) に。0 は静穏。"""
    if n is None:
        return None, None
    n = int(n)
    if n == 0:
        return "静穏", None
    if not 1 <= n <= 16:
        return None, None
    return _DIRS[n - 1], (n * 22.5) % 360


def rain_step(prev: bool | None, p10: float | None, p1h: float | None) -> tuple[bool | None, str | None]:
    """雨の状態を進める。(いまの状態, イベントの種類 or None)。"""
    if p10 is None and p1h is None:
        return prev, None
    if prev is None:
        return (p10 or 0) > 0 or (p1h or 0) > 0, None
    if prev is False:
        # 降り出しは 10 分間の降水量で決める
        if p10 is not None and p10 > 0:
            return True, "rain_start"
        return False, None
    # やみは 1 時間の降水量が 0（10 分間も 0）になったとき。欠けていれば判定しない
    if p1h is not None and p1h == 0 and not (p10 or 0) > 0:
        return False, "rain_stop"
    return True, None
