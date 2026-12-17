"""ナウキャストの試験用の偽の気象庁（時刻の一覧と合成のタイル）。"""
import datetime as dt
import io
import json
import pathlib
import re

import aiohttp
import yarl
from multidict import CIMultiDict, CIMultiDictProxy
from PIL import Image

from custom_components.jma_weather.const import AMEDAS_TABLE_URL, FORECAST_AREA_URL
from custom_components.jma_weather.nowcast_parse import tile_pixel

FX = pathlib.Path(__file__).parent / "fixtures"
UTC = dt.UTC
B0 = dt.datetime(2026, 12, 10, 0, 0, tzinfo=UTC)  # 09:00 JST
OITA = (33.2382, 131.6126)
OITA_STATION = (33 + 14.1 / 60, 131 + 37.1 / 60)  # 大分 83216
TABLE = json.loads((FX / "amedastable_min.json").read_text())
FA = json.loads((FX / "forecast_area_min.json").read_text())


def http_error(url, status):
    """本物の aiohttp.ClientResponseError（str() に URL が入る）を作る。"""
    u = yarl.URL(url)
    info = aiohttp.RequestInfo(u, "GET", CIMultiDictProxy(CIMultiDict()), u)
    return aiohttp.ClientResponseError(info, (), status=status, message="Forbidden")


def _ts(t):
    return t.strftime("%Y%m%d%H%M%S")


def _png(px=None, py=None, color=None):
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    if color is not None:
        im.putpixel((px, py), (*color, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class Fake:
    """時刻の一覧とタイルを返す。rain・thunder・tornado・nd は {分: 色}。"""

    def __init__(self, loc):
        self.loc = loc
        self.base = B0  # rain
        self.n3base = B0
        self.rain: dict[int, tuple] = {}
        self.thunder: dict[int, tuple] = {}
        self.tornado: dict[int, tuple] = {}
        self.nd: dict[str, tuple] = {}
        self.none_tiles: set[tuple[str, int]] = set()
        self.fail = False
        self.http_status: int | None = None  # 設定すると fail_elements のタイルが HTTP エラーになる
        self.fail_elements: set[str] = set()
        self.n1_lead = 0  # minutes by which N1 has a newer row than N2
        self.calls: list[str] = []

    async def json(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("down")
        if url == AMEDAS_TABLE_URL:
            return TABLE
        if url == FORECAST_AREA_URL:
            return FA
        if url.endswith("targetTimes_N1.json"):
            rows = [{"basetime": _ts(self.base - dt.timedelta(minutes=5 * k)),
                     "validtime": _ts(self.base - dt.timedelta(minutes=5 * k)),
                     "elements": ["hrpns", "hrpns_nd"]} for k in range(3)]
            if self.n1_lead:
                newer = _ts(self.base + dt.timedelta(minutes=self.n1_lead))
                rows.insert(0, {"basetime": newer, "validtime": newer, "elements": ["hrpns", "hrpns_nd"]})
            return rows
        if url.endswith("targetTimes_N2.json"):
            return [{"basetime": _ts(self.base), "validtime": _ts(self.base + dt.timedelta(minutes=5 * k)),
                     "elements": ["hrpns", "hrpns_nd"]} for k in range(12, 0, -1)]
        if url.endswith("targetTimes_N3.json"):
            rows = [{"basetime": _ts(self.n3base + dt.timedelta(minutes=5)),
                     "validtime": _ts(self.n3base + dt.timedelta(minutes=5)), "elements": ["liden"]}]
            rows += [{"basetime": _ts(self.n3base), "validtime": _ts(self.n3base + dt.timedelta(minutes=10 * k)),
                      "elements": ["thns", "thns_nd", "trns", "trns_nd"]} for k in range(6, -1, -1)]
            return rows
        raise OSError(f"unexpected {url}")

    async def tile(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("down")
        m = re.search(r"/nowc/(\d{14})/none/(\d{14})/surf/(\w+)/(\d+)/(\d+)/(\d+)\.png$", url)
        assert m, url
        base, valid, el, z = m.group(1), m.group(2), m.group(3), int(m.group(4))
        if el in self.fail_elements:
            raise http_error(url, self.http_status) if self.http_status else OSError("down")
        x, y, px, py = tile_pixel(*self.loc, z)
        if (int(m.group(5)), int(m.group(6))) != (x, y):
            return _png()
        bt = dt.datetime.strptime(base, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        vt = dt.datetime.strptime(valid, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        off = int((vt - bt).total_seconds() // 60)
        if el.endswith("_nd"):
            c = self.nd.get(el)
            return None if c is None else _png(px, py, c)
        if (el, off) in self.none_tiles:
            return None
        src = {"hrpns": self.rain, "thns": self.thunder, "trns": self.tornado}[el]
        return _png(px, py, src.get(off))

    def tile_calls(self):
        return [u for u in self.calls if u.endswith(".png")]

    def step(self, minutes=5):
        self.base += dt.timedelta(minutes=minutes)
        if (self.base - self.n3base) >= dt.timedelta(minutes=10):
            self.n3base += dt.timedelta(minutes=10)
