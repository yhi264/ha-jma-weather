"""気象庁の文章の気象情報（気象解説情報・府県気象防災速報）の一覧と本文を読む。HA に依存しない純関数。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from defusedxml import ElementTree as ET  # XXE/DoS 対策

# controlTitle -> kind
TEXT_KINDS = {
    "府県気象解説情報": "pref",
    "府県気象防災速報": "sokuho",
    "府県気象解説情報（潮位）": "tide",
    "地方気象解説情報": "region",
}
SENJO_HOURS = 3
# editorialOffice names in the index that differ from area.json's officeName
OFFICE_ALIASES = {"気象庁本庁": "気象庁"}


def center_of(area_json: dict, office: str) -> str | None:
    """県（office）を含む地方（centers）のコード。"""
    for code, c in (area_json or {}).get("centers", {}).items():
        if office in (c.get("children") or []):
            return code
    return None


def select_rows(rows: list, office: str, center: str | None) -> list[dict]:
    """一覧から地点の県と地方の行を選び、kind を足した写しを返す。PDF と全般は捨てる。"""
    out: list[dict] = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("dataType") == "pdf":
            continue
        kind = TEXT_KINDS.get(r.get("controlTitle") or "")
        if kind is None:
            continue
        codes = r.get("areaCodes") or []
        target = center if kind == "region" else office
        if target and target in codes:
            out.append({**r, "kind": kind})
    return out


def body_names(row: dict, area_json: dict) -> list[str]:
    """本文の XML のファイル名の候補。地方の報は、発表した気象台の県のコードで置かれている。"""
    name = row.get("jsonName") or ""
    if not name:
        return []
    names: list[str] = []
    if row.get("kind") == "region":
        office = row.get("editorialOffice")
        office = OFFICE_ALIASES.get(office, office)
        for code, o in (area_json or {}).get("offices", {}).items():
            if office and o.get("officeName") == office:
                names.append(name.rsplit("_", 1)[0] + "_" + code)
                break
    names.append(name)
    return names


def row_tags(row: dict) -> list[str]:
    tags: list[str] = []
    for t in row.get("infoTag") or []:
        for w in str(t.get("condition") or "").split():
            if w not in tags:
                tags.append(w)
    return tags


def _parse_dt(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def latest_report(rows: list[dict], kind: str, now: dt.datetime, hours: int = 24) -> dict | None:
    """kind の行のうち発表が最も新しいもの。発表から hours を過ぎていれば None。"""
    best, best_t = None, None
    for r in rows:
        if r.get("kind") != kind:
            continue
        t = _parse_dt(r.get("reportDatetime"))
        if t is not None and (best_t is None or t > best_t):
            best, best_t = r, t
    if best is None or now - best_t > dt.timedelta(hours=hours):
        return None
    return best


def senjo_active(rows: list[dict], class10: str, now: dt.datetime) -> dict | None:
    """地点の一次細分区域に、有効な線状降水帯の府県気象防災速報があれば {"row", "until"}。取消の行と、取り消された事象の行は除く。"""
    best = None
    # a cancelled event: eventIds carry a serial suffix ("..._<serial>"), so match on the part before "_"
    cancelled = {str(r.get("eventId") or "").split("_")[0] for r in rows
                 if r.get("infoType") == "取消" and r.get("eventId")}
    for r in rows:
        if r.get("kind") != "sokuho" or not any("線状降水帯" in t for t in row_tags(r)):
            continue
        if r.get("infoType") == "取消" or str(r.get("eventId") or "").split("_")[0] in cancelled:
            continue
        until = None
        chokuzen = r.get("senjouChokuzen") or []
        if chokuzen:
            for c in chokuzen:
                if c.get("class10Code") == class10:
                    v = _parse_dt(c.get("validTime"))
                    if v is not None and (until is None or v > until):
                        until = v
        else:
            if class10 in [a.get("code") for a in r.get("areaTag") or []]:
                rep = _parse_dt(r.get("reportDatetime"))
                if rep is not None:
                    until = rep + dt.timedelta(hours=SENJO_HOURS)
        if until is None or now >= until:
            continue
        rep = _parse_dt(r.get("reportDatetime"))
        if best is None or (rep and rep > best[1]):
            best = (r, rep or until, until)
    if best is None:
        return None
    return {"row": best[0], "until": best[2]}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name: str):
    if el is None:
        return None
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _text(el, name: str) -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None and c.text else ""


def parse_text_xml(xml_text: str) -> dict[str, Any]:
    """気象解説情報・府県気象防災速報の XML から、表題・見出し・タグ・区域・本文を取る。"""
    root = ET.fromstring(xml_text)
    head = _child(root, "Head")
    body = _child(root, "Body")
    headline_el = _child(head, "Headline")
    tags: list[str] = []
    areas: list[str] = []
    for info in headline_el if headline_el is not None else []:
        if _local(info.tag) != "Information" or info.get("type") != "情報タグ":
            continue
        for item in info:
            kind = _child(item, "Kind")
            for w in _text(kind, "Condition").split():
                if w not in tags:
                    tags.append(w)
            for area in _child(item, "Areas") if _child(item, "Areas") is not None else []:
                name = _text(area, "Name")
                if name and name not in areas:
                    areas.append(name)
    sections: dict[str, str] = {}
    for infos in body if body is not None else []:
        if _local(infos.tag) != "MeteorologicalInfos":
            continue
        for el in infos.iter():
            if _local(el.tag) != "Property":
                continue
            ptype = _text(el, "Type")
            text_el = _child(el, "Text")
            if ptype and text_el is not None and text_el.text:
                sections[ptype] = (sections.get(ptype, "") + "\n" + text_el.text.strip()).strip()
    notes = sections.get("補足事項", "")
    return {
        "title": _text(head, "Title"),
        "headline": _text(headline_el, "Text"),
        "tags": tags,
        "areas": areas,
        "report_datetime": _text(head, "ReportDateTime"),
        "info_type": _text(head, "InfoType"),
        "serial": _text(head, "Serial"),
        "event_id": _text(head, "EventID"),
        "summary": sections.get("気象概況", ""),
        "advice": sections.get("防災事項", ""),
        "notes": notes,
        "last_issue": "本号限り" in notes,
    }
