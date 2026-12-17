"""防災情報の詳細XML(JMX)解析（HA 非依存の純ロジック）。

JMX は名前空間付きだが、製品ごとに異なるため、要素はローカル名で走査する。
"""
from __future__ import annotations

import datetime as dt
from typing import Any
from xml.etree.ElementTree import Element  # 型注釈のみ（パースには使わない）

from defusedxml import ElementTree as ET  # 安全なパーサ（fromstring）。HA core 非同梱のため依存に明示済

from .const import KIROKU_AME_VALID_SEC, TATSUMAKI_FALLBACK_VALID_SEC


def _local(tag: str) -> str:
    """名前空間付きタグからローカル名を取り出す。"""
    return tag.rsplit("}", 1)[-1]


def _find_head(root: Element) -> Element:
    """Head 要素を返す（無ければ root）。Title 等が Control と Head の両方に出るため、
    Head 配下に限定して探すのに使う。"""
    for el in root.iter():
        if _local(el.tag) == "Head":
            return el
    return root


def _find_text(root: Element, localname: str) -> str:
    """最初に一致するローカル名要素のテキストを返す（深さ優先・全走査）。"""
    for el in root.iter():
        if _local(el.tag) == localname and el.text:
            return el.text.strip()
    return ""


def _iter_local(root: Element, localname: str):
    for el in root.iter():
        if _local(el.tag) == localname:
            yield el


def _parse_dt(s: str) -> dt.datetime | None:
    s = s.strip()
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return None


def _area_codes(root: Element) -> list[tuple[str, str]]:
    """全 Area 要素の (name, code) を返す。"""
    out: list[tuple[str, str]] = []
    for area in _iter_local(root, "Area"):
        name = ""
        code = ""
        for child in area:
            ln = _local(child.tag)
            if ln == "Name" and child.text:
                name = child.text.strip()
            elif ln == "Code" and child.text:
                code = child.text.strip()
        if code:
            out.append((name, code))
    return out


def _tatsumaki_areas(head: Element, type_suffix: str) -> list[tuple[str, str]] | None:
    """竜巻注意情報の Information（type が「竜巻注意情報（<type_suffix>）」）の Area の (name, code)。

    その Information が無ければ None（古い形式・見本）。
    """
    found = False
    out: list[tuple[str, str]] = []
    for info in _iter_local(head, "Information"):
        if info.get("type", "") != f"竜巻注意情報（{type_suffix}）":
            continue
        found = True
        for name, code in _area_codes(info):
            if (name, code) not in out:
                out.append((name, code))
    return out if found else None


def parse_tatsumaki(
    xml_text: str, office_code: str, now: dt.datetime, class20_code: str | None = None
) -> dict[str, Any]:
    """竜巻注意情報。発表かつ ValidDateTime 未経過で、地点が対象なら active。

    対象の判定は Head の「竜巻注意情報（市町村等）」に class20_code が載っているか
    （targets_area）。一覧の無い電文や class20_code を渡さないときは None にして、
    府県単位（フィードの office で絞った報）で判定する。office_code は API 互換のため受け取る。
    target_areas は一次細分区域等の名前（例: 大隅地方）。
    """
    root = ET.fromstring(xml_text)
    head = _find_head(root)
    info_type = _find_text(head, "InfoType")
    report_dt = _find_text(head, "ReportDateTime")
    headline = _find_text(head, "Text")
    valid_s = _find_text(head, "ValidDateTime")
    valid = _parse_dt(valid_s)
    if valid is None:
        rep = _parse_dt(report_dt)
        if rep is not None:
            valid = rep + dt.timedelta(seconds=TATSUMAKI_FALLBACK_VALID_SEC)

    municipalities = _tatsumaki_areas(head, "市町村等")
    targets_area: bool | None = None
    if class20_code and municipalities is not None:
        targets_area = class20_code in {c for _n, c in municipalities}
    regions = _tatsumaki_areas(head, "一次細分区域等") or []

    active = (
        (info_type == "発表")
        and (valid is not None)
        and (now < valid)
        and (targets_area is not False)
    )
    return {
        "active": active,
        "info_type": info_type,
        "report_datetime": report_dt,
        "valid_until": valid.isoformat() if valid else "",
        "headline": headline,
        "target_areas": [n for n, _c in regions],
        "targets_area": targets_area,
    }


def _info_tags(head: Element) -> list[str]:
    """Head の Headline にある 情報タグ の Condition を並べて返す（text_parse.parse_text_xml と同じ読み方）。"""
    tags: list[str] = []
    for headline in head:
        if _local(headline.tag) != "Headline":
            continue
        for info in headline:
            if _local(info.tag) != "Information" or info.get("type") != "情報タグ":
                continue
            for item in info:
                for kind in item:
                    if _local(kind.tag) != "Kind":
                        continue
                    for cond in kind:
                        if _local(cond.tag) == "Condition" and cond.text:
                            for w in cond.text.split():
                                if w not in tags:
                                    tags.append(w)
    return tags


def _has_info_tag_block(head: Element) -> bool:
    return any(
        _local(info.tag) == "Information" and info.get("type") == "情報タグ"
        for headline in head if _local(headline.tag) == "Headline"
        for info in headline
    )


def parse_kirokuame(xml_text: str, now: dt.datetime, source: str = "") -> dict[str, Any]:
    """記録的短時間大雨情報。情報タグがあればそれで、無ければ題・見出しの語で判定する。

    取消電文が無いため ReportDateTime から KIROKU_AME_VALID_SEC 以内なら active。
    """
    root = ET.fromstring(xml_text)
    head = _find_head(root)
    info_type = _find_text(head, "InfoType")
    title = _find_text(head, "Title")
    headline = _find_text(head, "Text")
    report_dt = _find_text(head, "ReportDateTime")
    if _has_info_tag_block(head):
        is_kiroku = any("記録的短時間大雨" in t for t in _info_tags(head))
    else:
        is_kiroku = ("記録的短時間大雨" in title) or ("記録的短時間大雨" in headline)
    rep = _parse_dt(report_dt)
    within = (
        rep is not None
        and now >= rep
        and (now - rep).total_seconds() <= KIROKU_AME_VALID_SEC
    )
    active = is_kiroku and (info_type != "取消") and within
    if not is_kiroku:
        # 通常の府県気象情報は記録的短時間大雨情報ではない（報として扱わない）
        return {"active": False, "info_type": "", "report_datetime": "", "headline": "", "source": ""}
    return {
        "active": active,
        "info_type": info_type,
        "report_datetime": report_dt,
        "headline": headline,
        "source": source,
    }
