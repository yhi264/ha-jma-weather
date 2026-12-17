"""気象庁のキキクル（危険度分布）と指定河川洪水予報の地図データを読む。HA に依存しない純関数。"""
from __future__ import annotations

import gzip
import math
import struct
from collections.abc import Iterable
from typing import Any

# Land/inundation tile colours, checked against JMA's legend SVGs on 2026-12-10.
RISK_COLORS: list[tuple[tuple[int, int, int], int]] = [
    ((255, 255, 255), 0),  # 今後の情報等に留意
    ((242, 231, 0), 1),
    ((255, 40, 0), 2),
    ((170, 0, 170), 3),
    ((12, 0, 12), 4),
]
KIKIKURU_LABELS = {0: "なし", 1: "注意", 2: "警戒", 3: "危険", 4: "災害切迫"}
RIVER_LABELS = {0: "なし", 1: "段階1", 2: "氾濫注意", 3: "氾濫警戒", 4: "氾濫危険", 5: "氾濫発生"}



def alert_level(element: str, level: int | None) -> int | None:
    """段階を警戒レベル相当（3 以上が警戒）に直す。なし・指定河川の段階 1 は None。"""
    if not level:
        return None
    if element == "river":
        return level if level >= 2 else None  # level 1 is below 氾濫注意
    return level + 1


def level_label(element: str, level: int | None) -> str | None:
    """段階の日本語の名前。知らない段階は数字のまま、None は None。"""
    if level is None:
        return None
    return (RIVER_LABELS if element == "river" else KIKIKURU_LABELS).get(level, str(level))


_KM_PER_DEG = 111.32

LatLon = tuple[float, float]


def risk_time(rows: list) -> tuple[str, str, str] | None:
    """時刻の一覧から最新（member == immed0）の (basetime, member, validtime)。"""
    for r in rows or []:
        if r.get("member") == "immed0":
            return r["basetime"], r["member"], r["validtime"]
    return None


# --- Mapbox Vector Tile (protobuf) ---


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _fields(buf: bytes):
    """(field, wire, value) を順に返す。長さ付きは bytes、varint は int、固定長は bytes。"""
    i, n = 0, len(buf)
    while i < n:
        key, i = _varint(buf, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            v, i = _varint(buf, i)
        elif wire == 1:
            v, i = buf[i:i + 8], i + 8
        elif wire == 2:
            ln, i = _varint(buf, i)
            v, i = buf[i:i + ln], i + ln
        elif wire == 5:
            v, i = buf[i:i + 4], i + 4
        else:
            raise ValueError(f"unsupported wire type {wire}")
        yield field, wire, v


def _packed(buf: bytes) -> list[int]:
    out, i = [], 0
    while i < len(buf):
        v, i = _varint(buf, i)
        out.append(v)
    return out


def _unzz(n: int) -> int:
    return (n >> 1) ^ -(n & 1)


def _value(buf: bytes) -> Any:
    for field, _wire, v in _fields(buf):
        if field == 1:
            return v.decode("utf-8")
        if field == 2:
            return struct.unpack("<f", v)[0]
        if field == 3:
            return struct.unpack("<d", v)[0]
        if field in (4, 5):
            return v if field == 5 or v < 2**63 else v - 2**64
        if field == 6:
            return _unzz(v)
        if field == 7:
            return bool(v)
    return None


def _lines(geom: list[int], extent: int) -> list[list[tuple[float, float]]]:
    parts: list[list[tuple[float, float]]] = []
    x = y = 0
    i = 0
    while i < len(geom):
        cmd, count = geom[i] & 7, geom[i] >> 3
        i += 1
        if cmd == 7:
            if parts and parts[-1]:
                parts[-1].append(parts[-1][0])
            continue
        for _ in range(count):
            x += _unzz(geom[i])
            y += _unzz(geom[i + 1])
            i += 2
            if cmd == 1:
                parts.append([])
            parts[-1].append((x / extent, y / extent))
    return [p for p in parts if len(p) >= 2]


def decode_mvt(data: bytes, layer: str) -> list[tuple[dict, list[list[tuple[float, float]]]]]:
    """指定レイヤーの線の地物を (properties, [頂点の列（タイル内 0〜1）]) で返す。"""
    out: list[tuple[dict, list[list[tuple[float, float]]]]] = []
    if not data:
        return out
    if data[:2] == b"\x1f\x8b":  # served gzipped without Content-Encoding
        data = gzip.decompress(data)
    for field, _w, lbuf in _fields(data):
        if field != 3:
            continue
        name, feats, keys, values, extent = None, [], [], [], 4096
        for f, _w2, v in _fields(lbuf):
            if f == 1:
                name = v.decode("utf-8")
            elif f == 2:
                feats.append(v)
            elif f == 3:
                keys.append(v.decode("utf-8"))
            elif f == 4:
                values.append(_value(v))
            elif f == 5:
                extent = v
        if name != layer:
            continue
        for fbuf in feats:
            tags: list[int] = []
            geom: list[int] = []
            for f, _w3, v in _fields(fbuf):
                if f == 2:
                    tags = _packed(v)
                elif f == 4:
                    geom = _packed(v)
            props = {keys[tags[k]]: values[tags[k + 1]] for k in range(0, len(tags) - 1, 2)}
            parts = _lines(geom, extent)
            if parts:
                out.append((props, parts))
    return out


# --- geometry ---


def tile_xy_to_latlon(z: int, x: int, y: int, u: float, v: float) -> LatLon:
    n = 2**z
    lon = (x + u) / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + v) / n))))
    return lat, lon


def _tile_of(lat: float, lon: float, z: int) -> tuple[int, int]:
    n = 2**z
    fx = (lon + 180.0) / 360.0 * n
    fy = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return int(fx), int(fy)


def tiles_for_radius(lat: float, lon: float, radius_km: float, z: int) -> list[tuple[int, int]]:
    """半径の外接矩形にかかるタイル。先頭は点を含むタイル。"""
    dlat = radius_km / _KM_PER_DEG
    dlon = radius_km / (_KM_PER_DEG * math.cos(math.radians(lat)))
    x0, y0 = _tile_of(lat + dlat, lon - dlon, z)
    x1, y1 = _tile_of(lat - dlat, lon + dlon, z)
    first = _tile_of(lat, lon, z)
    tiles = [first]
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            if (x, y) != first:
                tiles.append((x, y))
    return tiles


def dist_point_segment_km(lat: float, lon: float, a: LatLon, b: LatLon) -> float:
    """点と線分の最短距離（点のまわりを平面とみなす近似）。"""
    k = math.cos(math.radians(lat))
    ax, ay = (a[1] - lon) * k * _KM_PER_DEG, (a[0] - lat) * _KM_PER_DEG
    bx, by = (b[1] - lon) * k * _KM_PER_DEG, (b[0] - lat) * _KM_PER_DEG
    dx, dy = bx - ax, by - ay
    ln2 = dx * dx + dy * dy
    t = 0.0 if ln2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / ln2))
    return math.hypot(ax + t * dx, ay + t * dy)


def line_within(points: list[LatLon], lat: float, lon: float, radius_km: float) -> bool:
    if len(points) == 1:
        return dist_point_segment_km(lat, lon, points[0], points[0]) <= radius_km
    return any(dist_point_segment_km(lat, lon, points[i], points[i + 1]) <= radius_km
               for i in range(len(points) - 1))


def max_level_near(lines: Iterable[tuple[int, list[LatLon]]], lat: float, lon: float, radius_km: float) -> int:
    """(level, 頂点の列) のうち、半径以内にかかる線の最大の level。無ければ 0。"""
    best = 0
    for level, pts in lines:
        if level > best and line_within(pts, lat, lon, radius_km):
            best = level
    return best


def geojson_lines(doc: dict) -> list[tuple[dict, list[LatLon]]]:
    """GeoJSON の LineString・MultiLineString を (properties, [(lat, lon), ...]) に。"""
    out: list[tuple[dict, list[LatLon]]] = []
    for f in (doc or {}).get("features") or []:
        geom = f.get("geometry") or {}
        props = f.get("properties") or {}
        if geom.get("type") == "LineString":
            parts = [geom.get("coordinates") or []]
        elif geom.get("type") == "MultiLineString":
            parts = geom.get("coordinates") or []
        else:
            continue
        for part in parts:
            pts = [(float(c[1]), float(c[0])) for c in part]
            if pts:
                out.append((props, pts))
    return out
