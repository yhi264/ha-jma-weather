"""気象庁のナウキャスト（雨・雷・竜巻）のタイルと時刻の一覧を読む。HA に依存しない純関数。"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

JST = dt.timezone(dt.timedelta(hours=9))

# Tile colours checked against JMA's legend and real tiles on 2026-12-10.
RAIN_COLORS: list[tuple[tuple[int, int, int], tuple[float, str]]] = [
    ((242, 242, 255), (0.1, "0–1")),
    ((160, 210, 255), (1.0, "1–5")),
    ((33, 140, 255), (5.0, "5–10")),
    ((0, 65, 255), (10.0, "10–20")),
    ((250, 245, 0), (20.0, "20–30")),
    ((255, 245, 0), (20.0, "20–30")),
    ((255, 153, 0), (30.0, "30–50")),
    ((255, 40, 0), (50.0, "50–80")),
    ((180, 0, 104), (80.0, "80–")),
]
THUNDER_COLORS: list[tuple[tuple[int, int, int], int]] = [
    ((250, 245, 0), 1),
    ((255, 245, 0), 1),
    ((255, 170, 0), 2),
    ((255, 40, 0), 3),
    ((200, 0, 255), 4),
]
TORNADO_COLORS: list[tuple[tuple[int, int, int], int]] = [
    ((250, 245, 0), 1),
    ((255, 245, 0), 1),
    ((255, 40, 0), 2),
]
RAIN_NONE = (0.0, "0")
MAX_COLOR_DIFF = 60
GATE_MINUTES = 15


def tile_pixel(lat: float, lon: float, z: int) -> tuple[int, int, int, int]:
    """Web メルカトルのタイル番号 (x, y) とタイルの中の画素 (px, py)。"""
    n = 2**z
    fx = (lon + 180.0) / 360.0 * n
    fy = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    x, y = int(fx), int(fy)
    return x, y, min(int((fx - x) * 256), 255), min(int((fy - y) * 256), 255)


def classify(rgba: tuple[int, ...], table: list) -> Any:
    """画素の色を段階にする。透明はなし（雨は (0.0, "0")、雷・竜巻は 0）。遠い色は None。"""
    if len(rgba) > 3 and rgba[3] == 0:
        return RAIN_NONE if table is RAIN_COLORS else 0
    best, best_d = None, None
    for rgb, value in table:
        d = sum(abs(a - b) for a, b in zip(rgba[:3], rgb))
        if best_d is None or d < best_d:
            best, best_d = value, d
    if best_d is None or best_d > MAX_COLOR_DIFF:
        return None
    return best


def parse_time(s: str) -> dt.datetime:
    """UTC の YYYYMMDDHHMMSS を日本時間の aware な datetime にする。"""
    return dt.datetime.strptime(s, "%Y%m%d%H%M%S").replace(tzinfo=dt.UTC).astimezone(JST)


def rain_times(n1: list, n2: list) -> tuple[str, list[str]] | None:
    """雨の基準の basetime と、いま＋予測の validtime（古い順）。いまが N1 に無ければ None。"""
    if not n2:
        return None
    base = max(r["basetime"] for r in n2)
    if not any(r["basetime"] == base and r["validtime"] == base for r in n1):
        return None
    fc = sorted({r["validtime"] for r in n2 if r["basetime"] == base and r["validtime"] > base})
    return base, [base, *fc]


def n3_times(n3: list) -> tuple[str, list[str]] | None:
    """雷・竜巻の最新の basetime と、その validtime（古い順、先頭が basetime）。"""
    rows = [r for r in n3 if "thns" in r.get("elements", [])]
    if not rows:
        return None
    base = max(r["basetime"] for r in rows)
    valids = sorted({r["validtime"] for r in rows if r["basetime"] == base and r["validtime"] >= base})
    if not valids or valids[0] != base:
        return None
    return base, valids


def summarize(base: dt.datetime, series: list[tuple[dt.datetime, Any]], threshold: float) -> dict:
    """series（先頭がいま）を、いま・最大・最大の時刻・降り出しまでの分・成否にまとめる。"""

    def hit(v: float) -> bool:
        return v > 0 if threshold <= 0 else v >= threshold

    now = series[0][1] if series else None
    best, best_at, start_in, complete = None, None, None, True
    for t, v in series:
        if v is None:
            complete = False
            continue
        if best is None or v > best:
            best, best_at = v, t
        if start_in is None and hit(v):
            start_in = max(0, int(round((t - base).total_seconds() / 60)))
    if best is not None and best <= 0:
        best_at = None
    return {"now": now, "max": best, "max_at": best_at, "start_in": start_in,
            "any": start_in is not None, "complete": complete}


class EventGate:
    """同じ種類の通知を何度も流さないための抑え。"""

    def __init__(self, minutes: int = GATE_MINUTES) -> None:
        self._span = dt.timedelta(minutes=minutes)
        self._active = False
        self._last_true: dt.datetime | None = None

    def step(self, condition: bool, now: dt.datetime, emit_allowed: bool) -> bool:
        """条件を 1 回進める。流すべきなら True。"""
        if condition:
            self._last_true = now
            if not self._active:
                self._active = True
                return emit_allowed
            return False
        if self._active and self._last_true is not None and now - self._last_true >= self._span:
            self._active = False
        return False
