"""噴火警報・予報の一覧（warning.json）と火山の電文（VFVO50・53〜56・70）の解析（HA 非依存の純ロジック）。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from defusedxml import ElementTree as ET  # XXE/DoS 対策。HA core 非同梱のため依存に明示済

from .amedas_parse import distance_km

LatLon = tuple[float, float]

# 降灰の量のコード（旧: コード表 81、新: コード表 83）。噴石（75・40）は量に数えない
_ASH_CODES = {"70", "71", "72", "73", "30", "31", "32", "33", "34", "35", "36", "37"}
_ASH_HEAVY = {"72", "73", "32", "33", "34", "35", "36", "37"}
_VOLCANO_ACTIVE = {"01", "02", "03"}
# one rank for the old (70-73) and new (30-37) ash amount code tables (decision K-5); unknown codes are -1
_ASH_RANK = {"30": 0, "70": 0, "31": 1, "71": 1, "32": 2, "72": 2, "33": 3, "73": 3,
             "34": 4, "35": 5, "36": 6, "37": 7}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name: str):
    return next((c for c in el if _local(c.tag) == name), None) if el is not None else None


def _ctext(el, name: str) -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None and c.text else ""


def _first(el, name: str):
    for e in el.iter():
        if _local(e.tag) == name:
            return e
    return None


def _ftext(el, name: str) -> str:
    e = _first(el, name) if el is not None else None
    return (e.text or "").strip() if e is not None and e.text else ""


def _parse_dt(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def volcano_points(volcano_list: list) -> dict[str, tuple[str, LatLon]]:
    """volcano_list.json を code → (名前, (緯度, 経度)) に。"""
    out: dict[str, tuple[str, LatLon]] = {}
    for v in volcano_list or []:
        try:
            out[str(v["code"])] = (v.get("name_jp") or "", (float(v["latlon"][0]), float(v["latlon"][1])))
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return out


def _level_of(code: str) -> int | None:
    return int(code) - 10 if code in ("11", "12", "13", "14", "15") else None


def levels_for(
    warning_json: list, city: str, point: LatLon | None, points: dict, near_km: float = 60,
    selected: set[str] | None = None,
) -> dict[str, Any]:
    """市町村が対象の火山と、地点から near_km 以内の火山の、噴火警戒レベルの最大と一覧。

    selected を渡すと、近くの火山の代わりに選んだ火山を見る（距離を問わない）。市町村が対象の火山は常に見る。
    """
    volcanoes: list[dict[str, Any]] = []
    latest = ""
    for e in warning_json or []:
        infos = {i.get("type", ""): i.get("items") or [] for i in e.get("volcanoInfos") or []}
        target = next(iter(infos.get("噴火警報・予報（対象火山）", [])), None)
        if target is None:
            continue
        code = target.get("code", "")
        if code.startswith("3"):  # 海上・周辺海域
            continue
        cities_items = infos.get("噴火警報・予報（対象市町村等）", [])
        if any(i.get("code") == "03" for i in cities_items):  # 噴火警報（周辺海域）
            continue
        cities = {a.get("code") for i in cities_items for a in i.get("areas") or []}
        area = next(iter(target.get("areas") or []), {})
        vcode = area.get("code") or e.get("eventId") or ""
        name = area.get("name") or (points.get(vcode, ("", None))[0])
        dist = None
        if point is not None and vcode in points:
            dist = round(distance_km(point, points[vcode][1]), 1)
        if city in cities:
            relation = "target"
        elif selected:
            if vcode not in selected:
                continue
            relation = "selected"
        elif dist is not None and dist <= near_km:
            relation = "nearby"
        else:
            continue
        level = _level_of(code)
        action = next(iter(infos.get("噴火警報・予報（対象市町村の防災対応等）", [])), {}).get("name", "")
        volcanoes.append({
            "name": name, "code": vcode, "level": level,
            "keyword": None if level is not None else target.get("name", ""),
            "action": action, "relation": relation, "distance_km": dist,
        })
        latest = max(latest, e.get("reportDatetime") or "")
    levels = [v["level"] for v in volcanoes if v["level"] is not None]
    return {"level": max(levels, default=0), "volcanoes": volcanoes, "report_datetime": latest}


def _head(root) -> dict[str, str]:
    head = _first(root, "Head")
    return {
        "event_id": _ftext(head, "EventID"),
        "info_type": _ftext(head, "InfoType"),
        "report_datetime": _ftext(head, "ReportDateTime"),
        "headline": _ftext(_first(head, "Headline"), "Text") if head is not None else "",
        "title": _ftext(head, "Title"),
    }


def _body_infos(root, type_: str) -> list:
    body = _first(root, "Body")
    if body is None:
        return []
    return [e for e in body.iter() if _local(e.tag) == "VolcanoInfo" and e.get("type") == type_]


def _area_codes(el) -> set[str]:
    out = set()
    for a in el.iter():
        if _local(a.tag) == "Area":
            c = _ctext(a, "Code")
            if c:
                out.add(c)
    return out


def _volcano(root, prefix: str) -> tuple[str, str]:
    for info in _body_infos(root, f"{prefix}（対象火山）"):
        for a in info.iter():
            if _local(a.tag) == "Area":
                return _ctext(a, "Name"), _ctext(a, "Code")
    return "", ""


def parse_vfvo50(xml_text: str) -> dict[str, Any]:
    """噴火警報・予報。"""
    root = ET.fromstring(xml_text)
    out: dict[str, Any] = {**_head(root), "volcano": "", "volcano_code": "", "level": None,
                           "last_level": None, "condition": "", "cities": set(), "sea": False, "sea_cities": set()}
    out["volcano"], out["volcano_code"] = _volcano(root, "噴火警報・予報")
    for info in _body_infos(root, "噴火警報・予報（対象火山）"):
        item = _child(info, "Item")
        kind, last = _child(item, "Kind"), _child(item, "LastKind")
        out["level"] = _level_of(_ctext(kind, "Code"))
        out["last_level"] = _level_of(_ctext(last, "Code"))
        out["condition"] = _ctext(kind, "Condition")
        out["sea"] = _ctext(kind, "Code").startswith("3")  # surrounding-sea warning (same rule as levels_for)
        break
    for info in _body_infos(root, "噴火警報・予報（対象市町村等）"):
        out["cities"] |= {c for c in _area_codes(info) if len(c) == 7}
        for i in info:  # a city whose own item is 03 is a surrounding-sea warning, others in the bulletin are land
            if _local(i.tag) == "Item" and _ctext(_child(i, "Kind"), "Code") == "03":
                out["sea_cities"] |= {c for c in _area_codes(i) if len(c) == 7}
    return out


def parse_vfvo56(xml_text: str) -> dict[str, Any]:
    """噴火速報。取消の報は市町村なし。"""
    root = ET.fromstring(xml_text)
    out: dict[str, Any] = {**_head(root), "volcano": "", "volcano_code": "", "cities": set()}
    for info in _body_infos(root, "噴火速報"):
        for a in info.iter():
            if _local(a.tag) == "Area":
                out["volcano"], out["volcano_code"] = _ctext(a, "Name"), _ctext(a, "Code")
                break
    for info in _body_infos(root, "噴火速報（対象市町村等）"):
        out["cities"] |= {c for c in _area_codes(info) if len(c) == 7}
    if not out["volcano"]:
        title = out.get("title", "")
        parts = title.replace("　", " ").split()
        if len(parts) >= 2 and parts[0] == "火山名":
            out["volcano"] = parts[1]
    return out


def ash_rank(code: str) -> int:
    """降灰の量のコードの強さ。旧（70〜73）と新（30〜37）の表をまたいで比べられる。表に無いコードは -1。"""
    return _ASH_RANK.get(code, -1)


def ash_heavy(code: str) -> bool:
    """降灰の量が「やや多量」以上（新しい形式では 0.1mm 以上）か。"""
    return code in _ASH_HEAVY


def parse_ash(xml_text: str) -> dict[str, Any]:
    """降灰予報・火山灰予報（定時・速報・詳細、新旧）。市町村ごとの最大の量と、その降灰が続く最後の時刻。"""
    root = ET.fromstring(xml_text)
    head = _head(root)
    prefix = "火山灰予報" if _body_infos(root, "火山灰予報（対象火山）") else "降灰予報"
    volcano, vcode = _volcano(root, prefix)
    kind = ""
    for info in _body_infos(root, f"{prefix}（対象火山）"):
        name = _ftext(_first(info, "Kind"), "Name")
        if "（" in name:
            kind = name.rsplit("（", 1)[1].rstrip("）")
    by_city: dict[str, dict[str, Any]] = {}
    body = _first(root, "Body")
    for ash in (body.iter() if body is not None else []):
        if _local(ash.tag) != "AshInfo":
            continue
        start = _parse_dt(_ctext(ash, "StartTime"))
        end = _parse_dt(_ctext(ash, "EndTime"))
        for item in ash:
            if _local(item.tag) != "Item":
                continue
            k = _child(item, "Kind")
            code, name = _ctext(k, "Code"), _ctext(k, "Name")
            if code not in _ASH_CODES:
                continue
            for city in _area_codes(item):
                cur = by_city.setdefault(city, {"code": code, "name": name, "until": end,
                                                "heavy_from": None, "heavy_until": None})
                if ash_rank(code) > ash_rank(cur["code"]):
                    cur["code"], cur["name"] = code, name
                if end is not None and (cur["until"] is None or end > cur["until"]):
                    cur["until"] = end
                if ash_heavy(code):  # the heavy span is its own, not the whole report
                    if start is not None and (cur["heavy_from"] is None or start < cur["heavy_from"]):
                        cur["heavy_from"] = start
                    if end is not None and (cur["heavy_until"] is None or end > cur["heavy_until"]):
                        cur["heavy_until"] = end
    return {**head, "volcano": volcano, "volcano_code": vcode, "kind": kind, "by_city": by_city}


def _vrank(code: str) -> int:
    """VFVO70 のコードの強さ（00 < 01 < 02 < 03。読めなければ -1）。"""
    return int(code) if code.isdigit() else -1


def parse_vfvo70(xml_text: str) -> dict[str, Any]:
    """火山灰警報・注意報。コード 01〜03 で active、00 か Condition 解除で解除。"""
    root = ET.fromstring(xml_text)
    by_city: dict[str, dict[str, Any]] = {}
    for info in _body_infos(root, "火山灰警報・注意報（対象市町村等）"):
        for item in info:
            if _local(item.tag) != "Item":
                continue
            k = _child(item, "Kind")
            code, name, cond = _ctext(k, "Code"), _ctext(k, "Name"), _ctext(k, "Condition")
            active = code in _VOLCANO_ACTIVE and cond != "解除"
            last_code = _ctext(_child(item, "LastKind"), "Code")
            for city in _area_codes(item):
                prev = by_city.get(city)
                # a city listed twice in one bulletin keeps the strongest code (the bulletin is the city's full state)
                if prev is None or _vrank(code) > _vrank(prev["code"]):
                    by_city[city] = {"code": code, "name": name, "active": active, "last_code": last_code}
    return {**_head(root), "volcano": "", "by_city": by_city}


def watched_volcanoes(
    warned: list[dict], points: dict, point: LatLon | None, near_km: float = 60,
    selected: set[str] | None = None,
) -> list[dict[str, Any]]:
    """見ている火山の一覧（警報の有無を問わない）。

    市町村が対象の火山（warned の relation target）に、自動なら point から near_km 以内の火山を、
    選んだときは選んだ火山を足す。並びは対象、近い順。points が無ければ warned をそのまま使う。
    """
    level_of = {v["code"]: v.get("level") for v in warned}
    out: dict[str, dict[str, Any]] = {}
    for v in warned:
        if v.get("relation") == "target":
            out[v["code"]] = {k: v.get(k) for k in ("name", "code", "relation", "distance_km", "level")}
    if not points:
        for v in warned:
            out.setdefault(v["code"], {k: v.get(k) for k in ("name", "code", "relation", "distance_km", "level")})
        return list(out.values())
    for code, (name, ll) in points.items():
        if code in out:
            continue
        dist = round(distance_km(point, ll), 1) if point is not None else None
        if selected:
            if code not in selected:
                continue
            relation = "selected"
        elif dist is not None and dist <= near_km:
            relation = "nearby"
        else:
            continue
        out[code] = {"name": name, "code": code, "relation": relation, "distance_km": dist,
                     "level": level_of.get(code)}
    rank = {"target": 0, "selected": 1, "nearby": 1}
    return sorted(out.values(), key=lambda v: (rank.get(v["relation"], 2),
                                               v["distance_km"] if v["distance_km"] is not None else 1e9))
