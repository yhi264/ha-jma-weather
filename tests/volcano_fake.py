"""火山の試験用の偽の気象庁（噴火警報の一覧・火山の一覧・eqvol_l のフィード・本文）。"""
import copy
import datetime as dt
import json
import pathlib

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2021, 5, 14, 12, 40, tzinfo=JST)  # 降灰予報（速報）vfvo54_old の予報の時間内
WARN = json.loads((FX / "volcano_warning.json").read_text(encoding="utf-8"))
VLIST = json.loads((FX / "volcano_list_min.json").read_text(encoding="utf-8"))
FEED = "https://www.data.jma.go.jp/developer/xml/feed/eqvol_l.xml"
WARN_URL = "https://www.jma.go.jp/bosai/volcano/data/warning.json"
LIST_URL = "https://www.jma.go.jp/bosai/volcano/const/volcano_list.json"


def read(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


class VolcanoFake:
    def __init__(self):
        self.warn = copy.deepcopy(WARN)
        self.items: list[tuple[str, str, str]] = []  # (product, url, body)
        self.fail_feed = False
        self.fail_warn = False
        self.fail_list = False
        self.calls: list[str] = []
        self.n = 0

    def add(self, product: str, name: str) -> str:
        self.n += 1
        url = f"https://www.data.jma.go.jp/developer/xml/data/20260101000000_{self.n}_0_{product}_010000.xml"
        self.items.append((product, url, read(name)))
        return url

    async def json(self, url):
        self.calls.append(url)
        if url == WARN_URL:
            if self.fail_warn:
                raise OSError("down")
            return copy.deepcopy(self.warn)
        if url == LIST_URL:
            if self.fail_list:
                raise OSError("down")
            return copy.deepcopy(VLIST)
        raise AssertionError(url)

    async def text(self, url):
        self.calls.append(url)
        if url == FEED:
            if self.fail_feed:
                raise OSError("down")
            entries = "".join(
                f"<entry><title>{p}</title><id>{u}</id><updated>2026-01-01T00:00:00Z</updated>"
                f"<content type=\"text\">x</content></entry>" for p, u, _ in self.items)
            return f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'
        for _, u, t in self.items:
            if u == url:
                return t
        raise OSError(f"404 {url}")
