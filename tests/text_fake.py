"""文章の気象情報の試験用の偽の気象庁（一覧と本文）。固定データは実物を縮めたもの。"""
import copy
import datetime as dt
import json
import pathlib

from custom_components.jma_weather.area import AREA_URL
from custom_components.jma_weather.const import TEXT_INDEX_URL

FX = pathlib.Path(__file__).parent / "fixtures"
ROWS = json.loads((FX / "information_min.json").read_text())
AREA = {"centers": {"010900": {"name": "九州北部地方（山口県を含む）",
                               "children": ["400000", "440000"]}},
        "offices": {"400000": {"officeName": "福岡管区気象台"},
                    "440000": {"officeName": "大分地方気象台"}}}
VPFJ51 = (FX / "vpfj51_440000.xml").read_text()
VPBS50 = (FX / "vpbs50_440000.xml").read_text()
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 6, 9, 0, tzinfo=JST)


class TextFake:
    def __init__(self):
        self.rows = copy.deepcopy(ROWS)
        self.fail_index = False
        self.fail_bodies: set[str] = set()
        self.calls: list[str] = []

    async def json(self, url):
        self.calls.append(url)
        if url == AREA_URL:
            return AREA
        assert url.startswith(TEXT_INDEX_URL.split("?")[0]), url
        if self.fail_index:
            raise OSError("down")
        return copy.deepcopy(self.rows)

    async def text(self, url):
        self.calls.append(url)
        name = url.rsplit("/", 1)[-1].removesuffix(".xml")
        if name.endswith("_010900"):  # JMA files regional reports under the editorial office's code
            raise OSError("404")
        if name in self.fail_bodies or name.replace("_400000", "_010900") in self.fail_bodies:
            raise OSError("down")
        return VPBS50 if "_VPBS50_" in name else VPFJ51

    def add(self, header="VPFJ51", minutes=1, title="大分県気象解説情報（大雨）"):
        base = next(r for r in ROWS if r.get("header") == header)
        t = NOW + dt.timedelta(minutes=minutes)
        name = t.astimezone(dt.UTC).strftime("%Y%m%d%H%M%S") + f"_0_{header}_{base['areaCode']}"
        row = {**copy.deepcopy(base), "jsonName": name, "headTitle": title,
               "reportDatetime": t.isoformat()}
        self.rows.append(row)
        return name


