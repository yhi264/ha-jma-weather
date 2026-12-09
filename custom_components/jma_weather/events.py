"""前回と今回の取得結果を比べ、HA イベントに流す変化を求める（HA 非依存の純ロジック）。"""
from __future__ import annotations

from typing import Any

from .const import LEVEL_ADVISORY, LEVEL_SPECIAL, LEVEL_WARNING, PHENOMENA, code_info

_KIND_RANK = {LEVEL_ADVISORY: 1, LEVEL_WARNING: 2, LEVEL_SPECIAL: 3}
_PHENOMENON_NAME = {p["group"]: p["name"] for p in PHENOMENA}
INFO_KINDS = ("doshakei", "tatsumaki", "kirokuame")


def _strength(w: dict[str, Any]) -> tuple[int, int]:
    return (_KIND_RANK.get(w["kind"], 0), w["level"] or 0)


def _strongest_by_group(area: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """地点の警報一覧から、現象グループごとに最も強い報を返す。"""
    out: dict[str, dict[str, Any]] = {}
    for w in (area or {}).get("warnings", []):
        _name, kind, group = code_info(w["code"])
        rec = {"code": w["code"], "name": w["name"], "kind": kind, "level": w.get("level")}
        if group not in out or _strength(rec) > _strength(out[group]):
            out[group] = rec
    return out


def _change(before: dict | None, after: dict | None) -> str | None:
    if before is None and after is None:
        return None
    if before is None:
        return "issued"
    if after is None:
        return "cleared"
    if before["code"] == after["code"] and before["level"] == after["level"]:
        return None
    sb, sa = _strength(before), _strength(after)
    if sa > sb:
        return "upgraded"
    if sa < sb:
        return "downgraded"
    return "changed"


def diff_warnings(prev: dict[str, dict], curr: dict[str, dict]) -> list[dict[str, Any]]:
    """地点×現象グループごとの変化（発表・格上げ・格下げ・切替・解除）を返す。

    prev に無い地点（最初の取得）は比べない。
    """
    events: list[dict[str, Any]] = []
    for class20, area in curr.items():
        if class20 not in prev:
            continue
        before_map = _strongest_by_group(prev[class20])
        after_map = _strongest_by_group(area)
        for group in sorted(set(before_map) | set(after_map)):
            before, after = before_map.get(group), after_map.get(group)
            change = _change(before, after)
            if change is None:
                continue
            events.append({
                "class20_code": class20,
                "group": group,
                "phenomenon": _PHENOMENON_NAME.get(group, group),
                "change": change,
                "before": before,
                "after": after,
                "report_datetime": area.get("report_datetime", ""),
            })
    return events


def diff_info(prev: dict[str, Any] | None, curr: dict[str, Any]) -> list[dict[str, Any]]:
    """防災情報（土砂・竜巻・記録的短時間大雨）の新しい報を返す。prev が None なら空。"""
    if prev is None:
        return []
    events: list[dict[str, Any]] = []
    for kind in INFO_KINDS:
        cur = curr.get(kind) or {}
        old = prev.get(kind) or {}
        rdt = cur.get("report_datetime", "")
        if not rdt:
            continue
        if (cur.get("info_type"), rdt) == (old.get("info_type"), old.get("report_datetime")):
            continue
        events.append({"kind": kind, **cur})
    return events
