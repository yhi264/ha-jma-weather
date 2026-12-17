"""キキクルの試験用の合成データ（MVT・PNG・GeoJSON・時刻の一覧）。"""
from __future__ import annotations

import datetime as dt
import io
import math
import struct

from PIL import Image

# --- minimal protobuf writer for Mapbox Vector Tiles ---


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _key(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _ld(field: int, data: bytes) -> bytes:
    return _key(field, 2) + _varint(len(data)) + data


def _zz(n: int) -> int:
    return (n << 1) ^ (n >> 63)


def _value(v) -> bytes:
    if isinstance(v, bool):
        return _key(7, 0) + _varint(int(v))
    if isinstance(v, str):
        return _ld(1, v.encode())
    if isinstance(v, float):
        return _key(3, 1) + struct.pack("<d", v)
    if isinstance(v, int):
        return _key(6, 0) + _varint(_zz(v)) if v < 0 else _key(5, 0) + _varint(v)
    raise TypeError(v)


def mvt(layers: dict[str, list[tuple[dict, list[list[tuple[int, int]]]]]], extent: int = 4096) -> bytes:
    """{layer: [(props, [[(x, y), ...], ...])]} を MVT の bytes にする（線だけ）。"""
    tile = b""
    for name, feats in layers.items():
        keys: list[str] = []
        values: list = []
        body = _ld(1, name.encode())
        for props, parts in feats:
            tags: list[int] = []
            for k, v in props.items():
                if k not in keys:
                    keys.append(k)
                if v not in values:
                    values.append(v)
                tags += [keys.index(k), values.index(v)]
            geom: list[int] = []
            cx = cy = 0
            for part in parts:
                geom.append((1 & 7) | (1 << 3))
                x, y = part[0]
                geom += [_zz(x - cx), _zz(y - cy)]
                cx, cy = x, y
                geom.append((2 & 7) | ((len(part) - 1) << 3))
                for x, y in part[1:]:
                    geom += [_zz(x - cx), _zz(y - cy)]
                    cx, cy = x, y
            feat = _ld(2, b"".join(_varint(t) for t in tags)) + _key(3, 0) + _varint(2)
            feat += _ld(4, b"".join(_varint(g) for g in geom))
            body += _ld(2, feat)
        for k in keys:
            body += _ld(3, k.encode())
        for v in values:
            body += _ld(4, _value(v))
        body += _key(5, 0) + _varint(extent) + _key(15, 0) + _varint(2)
        tile += _ld(3, body)
    return tile


def latlon_to_tile_xy(lat: float, lon: float, z: int, extent: int = 4096) -> tuple[int, int, int, int]:
    """(タイル x, タイル y, タイル内の整数座標 x, y)。"""
    n = 2**z
    fx = (lon + 180.0) / 360.0 * n
    fy = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    x, y = int(fx), int(fy)
    return x, y, int((fx - x) * extent), int((fy - y) * extent)


def offset(lat: float, lon: float, north_km: float, east_km: float) -> tuple[float, float]:
    return (lat + north_km / 111.32, lon + east_km / (111.32 * math.cos(math.radians(lat))))


def png(px=None, py=None, color=None) -> bytes:
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    if color is not None:
        im.putpixel((px, py), (*color, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def ts(t: dt.datetime) -> str:
    return t.strftime("%Y%m%d%H%M%S")


# --- fake JMA for the coordinator ---

import re  # noqa: E402

from nowcast_fake import http_error  # noqa: E402

from custom_components.jma_weather.nowcast_parse import tile_pixel  # noqa: E402

UTC = dt.UTC
B0 = dt.datetime(2026, 12, 10, 0, 0, tzinfo=UTC)  # 09:00 JST
OITA = (33.2382, 131.6126)


class KikikuruFake:
    """時刻の一覧・PNG・MVT・GeoJSON を返す偽の気象庁。

    land / inund: 点の画素の色（None は透明）。flood: [(level, [(lat, lon), ...])]。
    river / river_nation: [(props, [(lat, lon), ...])]。none_tiles: {(element, x, y)} は 404。
    fail: {element} は例外。fail_times は時刻の一覧の例外。
    """

    def __init__(self, loc=OITA):
        self.loc = loc
        self.base = B0
        self.land = None
        self.inund = None
        self.flood: list = []
        self.river: list = []
        self.river_nation: list = []
        self.none_tiles: set = set()
        self.fail: set = set()
        self.fail_times = False
        self.http_status: int | None = None  # 設定すると fail のタイルが HTTP エラーになる
        self.calls: list[str] = []

    def _rows(self):
        return [{"basetime": ts(self.base - dt.timedelta(minutes=10 * k)), "member": f"immed{k}",
                 "validtime": ts(self.base - dt.timedelta(minutes=10 * k)),
                 "elements": ["land", "inund", "flood", "designated_river", "designated_river_nation"]}
                for k in range(3)]

    async def json(self, url):
        self.calls.append(url)
        if url.endswith("targetTimes.json"):
            if self.fail_times:
                raise OSError("down")
            return self._rows()
        m = re.search(r"/surf/(\w+)/data\.geojson", url)
        assert m, url
        el = m.group(1)
        if el in self.fail or ("river" in self.fail):
            raise OSError("down")
        feats = self.river if el == "designated_river" else self.river_nation
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": p,
             "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in pts]}}
            for p, pts in feats]}

    async def tile(self, url):
        self.calls.append(url)
        m = re.search(r"/risk/(\d{14})/(\w+)/(\d{14})/surf/(\w+)/(\d+)/(\d+)/(\d+)\.(png|pbf)$", url)
        assert m, url
        el, z, x, y = m.group(4), int(m.group(5)), int(m.group(6)), int(m.group(7))
        if el in self.fail:
            raise http_error(url, self.http_status) if self.http_status else OSError("down")
        if (el, x, y) in self.none_tiles:
            return None
        if el in ("land", "inund"):
            color = getattr(self, el)
            tx, ty, px, py = tile_pixel(*self.loc, z)
            if color is None or (tx, ty) != (x, y):
                return png()
            return png(px, py, color)
        feats = []
        for level, pts in self.flood:
            part = []
            for lat, lon in pts:
                n = 2**z
                fx = (lon + 180.0) / 360.0 * n
                fy = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
                part.append((int((fx - x) * 4096), int((fy - y) * 4096)))
            feats.append(({"level": level, "type": "pref"}, [part]))
        return mvt({"flood": feats}) if feats else b""
