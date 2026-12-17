"""前回と今回の取得結果を比べ、HA イベントに流す変化を求める（HA 非依存の純ロジック）。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from .const import KIROKU_DEDUP_SEC, LEVEL_ADVISORY, LEVEL_SPECIAL, LEVEL_WARNING, PHENOMENA, kind_of, phenomenon_of

_KIND_RANK = {LEVEL_ADVISORY: 1, LEVEL_WARNING: 2, LEVEL_SPECIAL: 3}
_PHENOMENON_NAME = {p["group"]: p["name"] for p in PHENOMENA}
INFO_KINDS = ("tatsumaki", "kirokuame")


def _strength(w: dict[str, Any]) -> tuple[int, int]:
    return (_KIND_RANK.get(w["kind"], 0), w["level"] or 0)


def _strongest_by_group(area: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """地点の警報一覧から、現象グループごとに最も強い報を返す。"""
    out: dict[str, dict[str, Any]] = {}
    for w in (area or {}).get("warnings", []):
        kind = kind_of(w["code"], w.get("name", ""))
        group = phenomenon_of(w["code"], w.get("name", ""))
        if group == "unknown":
            # 表に無いコードは 1 つにまとめず、コードごとに別の現象として扱う
            group = f"unknown_{w['code']}"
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


def _parse_dt(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def is_older(a: str, b: str) -> bool:
    """発表時刻 a が b より古いか（どちらか読めなければ False）。"""
    da, db = _parse_dt(a), _parse_dt(b)
    return da is not None and db is not None and da < db


def merge_info_last(
    prev: dict[str, Any] | None, curr: dict[str, Any], dedup_sec: int | None = None
) -> dict[str, Any]:
    """比較用の前回の記録を更新する。報が空（フィードから流れ落ちた）の種類は前の報を保つ。

    別の形式の写しとして流さなかった記録的短時間大雨の報は、印（_absorbed）を付けて写しで保つ。
    印の付いた報は次の報をまとめる基準にしない（流した報 1 つがまとめるのは、別の形式の写し 1 つまで）。
    """
    if dedup_sec is None:
        dedup_sec = KIROKU_DEDUP_SEC
    out = dict(prev or {})
    for kind in INFO_KINDS:
        cur = curr.get(kind) or {}
        old = out.get(kind) or {}
        if cur.get("report_datetime"):
            if _same_report(cur, old):
                if old.get("_absorbed"):
                    out[kind] = {**cur, "_absorbed": True}  # keep the mark across repeat polls
                else:
                    out[kind] = cur
            elif prev is not None and _absorbed_copy(kind, cur, old, dedup_sec):
                out[kind] = {**cur, "_absorbed": True}
            else:
                out[kind] = cur
        elif kind not in out:
            out[kind] = cur
    return out


def _same_report(cur: dict[str, Any], old: dict[str, Any]) -> bool:
    return (cur.get("info_type"), cur.get("report_datetime"), cur.get("source")) == (
        old.get("info_type"), old.get("report_datetime"), old.get("source"))


def _absorbed_copy(kind: str, cur: dict[str, Any], old: dict[str, Any], dedup_sec: int) -> bool:
    """cur が old（流した報）の別の形式の写しか。old 自体が写しなら基準にしない。"""
    return (
        kind == "kirokuame"
        and not old.get("_absorbed")
        and cur.get("source") != old.get("source")
        and bool(old.get("report_datetime"))
        and not is_older(cur.get("report_datetime", ""), old.get("report_datetime", ""))
        and _within(cur.get("report_datetime", ""), old["report_datetime"], dedup_sec)
    )


def _within(a: str, b: str, sec: int) -> bool:
    try:
        return abs((dt.datetime.fromisoformat(a) - dt.datetime.fromisoformat(b)).total_seconds()) <= sec
    except (ValueError, TypeError):
        return False


def diff_info(
    prev: dict[str, Any] | None, curr: dict[str, Any], dedup_sec: int | None = None
) -> list[dict[str, Any]]:
    """防災情報（竜巻・記録的短時間大雨）の新しい報を返す。prev が None なら空。

    prev は merge_info_last で作った記録。前回より古い報では流さない。
    記録的短時間大雨は、新旧の形式（source が違う）で発表時刻が dedup_sec 以内なら同じ報として流さない。
    基準は前回に流した報で、流さなかった写し（_absorbed の印）は基準にしない。
    """
    if dedup_sec is None:
        dedup_sec = KIROKU_DEDUP_SEC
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
        if is_older(rdt, old.get("report_datetime", "")):
            continue  # 古いフィードの写しが返った
        if _absorbed_copy(kind, cur, old, dedup_sec):
            continue  # 同じ記録的短時間大雨が別の形式で届いた
        events.append({"kind": kind, **cur})
    return events
