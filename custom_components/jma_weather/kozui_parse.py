"""指定河川洪水予報（VXKO）の電文の Head と、同梱の川の一覧を読む。HA に依存しない純関数。

本番の配信は Body が空なので、Head（題・見出し・予報区域・府県予報区等）だけを使う。
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from functools import lru_cache
from typing import Any

from defusedxml import ElementTree as ET  # XXE/DoS 対策

_INFO_AREA = "指定河川洪水予報（予報区域）"
_INFO_OFFICE = "指定河川洪水予報（府県予報区等）"
_LEVEL_IN_NAME = re.compile(r"レベル([2-5２-５])")
_ZEN = str.maketrans("２３４５", "2345")

# 予報区域のコードの頭 2 桁 → 地方（国の管理する川）・都道府県（都道府県の管理する川）
_REGIONS = {
    "81": "北海道", "82": "東北", "83": "関東", "84": "北陸", "85": "中部",
    "86": "近畿", "87": "中国", "88": "四国", "89": "九州",
}
_PREFS = (
    "北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 神奈川県 "
    "新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 "
    "奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県 高知県 福岡県 佐賀県 長崎県 "
    "熊本県 大分県 宮崎県 鹿児島県 沖縄県"
).split()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name: str):
    if el is None:
        return None
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _ctext(el, name: str) -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None else ""


def _iter(el, name: str):
    for e in el.iter():
        if _local(e.tag) == name:
            yield e


def level_of(code: str, name: str) -> int | None:
    """種類のコード（と名前）から段階。10 は解除で 0。決まらなければ None。"""
    if len(code) == 2 and code.isdigit():
        head = int(code[0])
        if head == 1:
            return 0
        if 2 <= head <= 5:
            return head
    m = _LEVEL_IN_NAME.search(name or "")
    return int(m.group(1).translate(_ZEN)) if m else None


def parse_vxko(xml_text: str) -> dict[str, Any] | None:
    """VXKO の Head を読む。段階が決まらない電文（取消を除く）は None。"""
    root = ET.fromstring(xml_text)
    head = next(_iter(root, "Head"), None)
    if head is None:
        return None
    info_type = _ctext(head, "InfoType")
    headline = _child(head, "Headline")
    kind = kind_code = condition = river_name = ""
    river_code = _ctext(head, "EventID")
    offices: list[str] = []
    for info in (_iter(headline, "Information") if headline is not None else ()):
        t = info.get("type")
        if t == _INFO_AREA:
            item = _child(info, "Item")
            k = _child(item, "Kind")
            kind, kind_code, condition = _ctext(k, "Name"), _ctext(k, "Code"), _ctext(k, "Condition")
            area = next(_iter(item, "Area"), None) if item is not None else None
            if area is not None:
                river_name = _ctext(area, "Name")
                river_code = _ctext(area, "Code") or river_code
        elif t == _INFO_OFFICE:
            offices = [_ctext(a, "Code") for a in _iter(info, "Area") if _ctext(a, "Code")]
    level = level_of(kind_code, kind)
    if level is None:
        if info_type != "取消":
            return None
        level = 0
    try:
        rdt = dt.datetime.fromisoformat(_ctext(head, "ReportDateTime"))
    except ValueError:
        return None
    try:
        serial = int(_ctext(head, "Serial"))
    except ValueError:
        serial = 0
    return {
        "river_code": river_code,
        "river_name": river_name or load_rivers().get(river_code, ""),
        "kind": kind,
        "kind_code": kind_code,
        "condition": condition,
        "level": level,
        "info_type": info_type,
        "report_datetime": rdt,
        "serial": serial,
        "headline": _ctext(headline, "Text"),
        "offices": offices,
        "title": _ctext(head, "Title"),
    }


def newer(a: dict, b: dict) -> bool:
    """a が b より新しい電文か（発表時刻、同じなら Serial）。"""
    return (a["report_datetime"], a["serial"]) > (b["report_datetime"], b["serial"])


@lru_cache(maxsize=1)
def load_rivers() -> dict[str, str]:
    """同梱の予報区域の一覧（コード → 名前。気象庁の個別コード表 AreaFloodForecast）。"""
    path = pathlib.Path(__file__).with_name("rivers.json")
    return json.loads(path.read_text(encoding="utf-8"))


def river_label(code: str, name: str) -> str:
    """選ぶ画面の表示 `名前（地方）`。地方が分からなければ名前だけ。"""
    head = code[:2]
    region = _REGIONS.get(head)
    if region is None and head.isdigit() and 1 <= int(head) <= 47:
        region = _PREFS[int(head) - 1]
    return f"{name}（{region}）" if region else name


def prefecture_name(office_code: str) -> str:
    """府県予報区のコードの頭 2 桁から都道府県名。分からなければ空。"""
    head = (office_code or "")[:2]
    if head.isdigit() and 1 <= int(head) <= 47:
        return _PREFS[int(head) - 1]
    return ""


def watched_rivers_text(names: list[str], office_code: str) -> str:
    """見張る川の表示（選んだ川の名前、空なら府県の指定河川すべて）。"""
    if names:
        return "、".join(names)
    pref = prefecture_name(office_code)
    return f"{pref}の指定河川すべて" if pref else "府県の指定河川すべて"
