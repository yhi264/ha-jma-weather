"""台風解析・予報情報（VPTW6x）と暴風域に入る確率（VPTA50）の解析と、暴風域の判定（HA 非依存の純ロジック）。"""
from __future__ import annotations

import datetime as dt
import math
import re
from typing import Any

from defusedxml import ElementTree as ET  # XXE/DoS 対策。HA core 非同梱のため依存に明示済

from .amedas_parse import distance_km as _gc_km

LatLon = tuple[float, float]

_KM_PER_DEG = 111.32
_COORD = re.compile(r"^([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)")
# 8 方位の向き（北から時計回りの度）
_DIRS = {"北": 0, "北東": 45, "東": 90, "南東": 135, "南": 180, "南西": 225, "西": 270, "北西": 315}
_ENDED_REMARKS = ("消滅", "可能性が小さくなった")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first(el, name: str):
    for e in el.iter():
        if _local(e.tag) == name:
            return e
    return None


def _text(el, name: str) -> str:
    e = _first(el, name) if el is not None else None
    return (e.text or "").strip() if e is not None and e.text else ""


def _coord(s: str) -> LatLon | None:
    m = _COORD.match(s.strip()) if s else None
    return (float(m.group(1)), float(m.group(2))) if m else None


def _int(s: str) -> int | None:
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _parse_dt(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def _axes(part) -> list[dict] | None:
    """WarningAreaPart の Circle/Axes を [{direction, radius_km}] に。半径が無ければ None。"""
    if part is None:
        return None
    axes: list[dict] = []
    for ax in part.iter():
        if _local(ax.tag) != "Axis":
            continue
        direction = ""
        radius = None
        for c in ax:
            ln = _local(c.tag)
            if ln == "Direction":
                direction = (c.text or "").strip() or c.get("condition") or c.get("description") or ""
            elif ln == "Radius" and c.get("unit") == "km" and c.text:
                try:
                    radius = float(c.text)
                except ValueError:
                    radius = None
        if radius is not None:
            axes.append({"direction": direction.removesuffix("側"), "radius_km": radius})
    return axes or None


def _center(info) -> LatLon | None:
    for e in info.iter():
        if _local(e.tag) in ("Coordinate", "BasePoint") and e.get("type") == "中心位置（度）":
            return _coord(e.text or "")
    return None


def _warning_part(info, kind: str):
    for e in info.iter():
        if _local(e.tag) == "WarningAreaPart" and e.get("type") == kind:
            return e
    return None


def _max_wind(info) -> int | None:
    for e in info.iter():
        if _local(e.tag) == "WindSpeed" and e.get("type") == "最大風速" and e.get("unit") == "m/s":
            return _int((e.text or "").strip())
    return None


def parse_vptw(xml_text: str) -> dict[str, Any]:
    """台風解析・予報情報（５日予報）を辞書に。"""
    root = ET.fromstring(xml_text)
    head = _first(root, "Head")
    out: dict[str, Any] = {
        "event_id": _text(head, "EventID"),
        "info_type": _text(head, "InfoType"),
        "report_datetime": _text(head, "ReportDateTime"),
        "serial": _text(head, "Serial"),
        "number": "", "name": "", "name_kana": "", "remark": "", "typhoon_class": "",
        "center": None, "pressure": None, "max_wind": None, "location": "",
        "storm": None, "analysis_time": None, "forecasts": [],
    }
    for info in root.iter():
        if _local(info.tag) != "MeteorologicalInfo":
            continue
        dte = next((c for c in info if _local(c.tag) == "DateTime"), None)
        if dte is None:
            continue
        typ = dte.get("type") or ""
        if typ == "実況":
            out["analysis_time"] = _parse_dt((dte.text or "").strip())
            name_part = _first(info, "TyphoonNamePart")
            out["number"] = _text(name_part, "Number")
            out["name"] = _text(name_part, "Name")
            out["name_kana"] = _text(name_part, "NameKana")
            out["remark"] = _text(name_part, "Remark")
            out["typhoon_class"] = _text(info, "TyphoonClass")
            out["center"] = _center(info)
            for e in info.iter():
                if _local(e.tag) == "Pressure" and e.get("type") == "中心気圧":
                    out["pressure"] = _int((e.text or "").strip())
                    break
            out["max_wind"] = _max_wind(info)
            out["location"] = _text(info, "Location")
            out["storm"] = _axes(_warning_part(info, "暴風域"))
        elif typ.startswith("予報"):
            t = _parse_dt((dte.text or "").strip())
            c = _center(info)
            if t is None or c is None:
                continue
            out["forecasts"].append({"time": t, "center": c, "warning": _axes(_warning_part(info, "暴風警戒域"))})
    out["forecasts"].sort(key=lambda f: f["time"])
    return out


def parse_vpta(xml_text: str) -> dict[str, Any]:
    """台風の暴風域に入る確率。1 日積算を 24h、5 日積算を 5d として区域ごとに。"""
    root = ET.fromstring(xml_text)
    head = _first(root, "Head")
    probs: dict[str, dict[str, int]] = {}
    keys = {"台風の暴風域に入る確率（1日積算）": "24h", "台風の暴風域に入る確率（5日積算）": "5d"}
    for info in root.iter():
        if _local(info.tag) != "MeteorologicalInfo":
            continue
        key = keys.get(info.get("type") or "")
        if key is None:
            continue
        for item in info:
            if _local(item.tag) != "Item":
                continue
            area = next((c for c in item if _local(c.tag) == "Area"), None)
            code = _text(area, "Code") if area is not None else ""
            val = _int(_text(item, "FiftyKtWindProbability"))
            if code and val is not None:
                probs.setdefault(code, {})[key] = val
    return {
        "event_id": _text(head, "EventID"),
        "report_datetime": _text(head, "ReportDateTime"),
        "info_type": _text(head, "InfoType"),
        "probs": {c: {"24h": v.get("24h", 0), "5d": v.get("5d", 0)} for c, v in probs.items()},
    }


def is_typhoon(tc: dict) -> bool:
    """熱帯擾乱種類が台風（TS 以上）か。"""
    return (tc.get("typhoon_class") or "").startswith("台風")


def is_ended(tc: dict, now: dt.datetime, max_age_h: int = 12) -> bool:
    """終わった台風か（消滅・発生の見込みなし・温帯低気圧・取消・報が古い）。"""
    if tc.get("info_type") == "取消":
        return True
    if any(r in (tc.get("remark") or "") for r in _ENDED_REMARKS):
        return True
    if "温帯低気圧" in (tc.get("typhoon_class") or ""):
        return True
    rep = _parse_dt(tc.get("report_datetime") or "")
    return rep is None or now - rep > dt.timedelta(hours=max_age_h)


def _bearing(a: LatLon, b: LatLon) -> float:
    """a から b への方位（度、北 0・時計回り）。"""
    la1, la2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    x = math.sin(dl) * math.cos(la2)
    y = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def radius_toward(axes: list[dict] | None, bearing_deg: float) -> float:
    """その向きの半径。全域ならその半径、向きの軸が無ければ最大（安全側）。"""
    if not axes:
        return 0.0
    for ax in axes:
        if ax["direction"] == "全域":
            return ax["radius_km"]
    sector = round(bearing_deg / 45.0) % 8 * 45
    for ax in axes:
        if _DIRS.get(ax["direction"]) == sector:
            return ax["radius_km"]
    return max(ax["radius_km"] for ax in axes)


def distance_km(tc: dict, point: LatLon) -> float | None:
    c = tc.get("center")
    return None if c is None else _gc_km(c, point)


def in_storm(tc: dict, point: LatLon) -> bool:
    """地点が実況の暴風域の中か。"""
    c = tc.get("center")
    if c is None or not tc.get("storm"):
        return False
    return _gc_km(c, point) <= radius_toward(tc["storm"], _bearing(c, point))


def _seg(point: LatLon, a: LatLon, b: LatLon) -> tuple[float, float]:
    """点から線分 ab への距離（km）と、最も近い位置の割合 t（0〜1）。点のまわりを平面とみなす。"""
    lat, lon = point
    k = math.cos(math.radians(lat))
    ax, ay = (a[1] - lon) * k * _KM_PER_DEG, (a[0] - lat) * _KM_PER_DEG
    bx, by = (b[1] - lon) * k * _KM_PER_DEG, (b[0] - lat) * _KM_PER_DEG
    dx, dy = bx - ax, by - ay
    ln2 = dx * dx + dy * dy
    t = 0.0 if ln2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / ln2))
    return math.hypot(ax + t * dx, ay + t * dy), t


def warning_area_eta(tc: dict, point: LatLon) -> dt.datetime | None:
    """予報の暴風警戒域（円と、続く 2 つの円を結ぶ帯）に地点が最初に入る予報の時刻。

    実況の暴風域から最初の予報円の暴風警戒域までの帯も見る（当たれば実況の時刻。円そのものは in_storm が見る）。
    """
    fcs = [f for f in tc.get("forecasts") or [] if f.get("center")]
    c0, storm, t0 = tc.get("center"), tc.get("storm"), tc.get("analysis_time")
    if c0 and storm and t0 and fcs and fcs[0].get("warning"):
        f = fcs[0]
        d, t = _seg(point, c0, f["center"])
        r1 = radius_toward(storm, _bearing(c0, point))
        r2 = radius_toward(f["warning"], _bearing(f["center"], point))
        if d <= r1 + (r2 - r1) * t:
            return t0
    for i, f in enumerate(fcs):
        if f.get("warning"):
            r = radius_toward(f["warning"], _bearing(f["center"], point))
            if _gc_km(f["center"], point) <= r:
                return f["time"]
        if i + 1 < len(fcs) and f.get("warning") and fcs[i + 1].get("warning"):
            g = fcs[i + 1]
            d, t = _seg(point, f["center"], g["center"])
            r1 = radius_toward(f["warning"], _bearing(f["center"], point))
            r2 = radius_toward(g["warning"], _bearing(g["center"], point))
            if d <= r1 + (r2 - r1) * t:
                return f["time"]
    return None


def prob_for(vpta: dict, codes: list[str]) -> dict | None:
    """codes を順に引き、最初に見つかった区域の確率。"""
    probs = vpta.get("probs") or {}
    for c in codes:
        if c and c in probs:
            return probs[c]
    return None
