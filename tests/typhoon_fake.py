"""台風の試験用の偽の気象庁（2 つのフィードと本文）。本文は気象庁の見本を、中心と時刻だけ書き換えて使う。"""
import datetime as dt
import pathlib

from custom_components.jma_weather.area import AREA_URL

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 9, 1, 12, 0, tzinfo=JST)
OITA = (33.2382, 131.6126)
STORM = (FX / "vptw60_storm.xml").read_text()  # TC1725 TALIM、実況 +25.5+125.5/、暴風域 150 km
TD = (FX / "vptw_td.xml").read_text()          # TC1725 熱帯低気圧（台風発生予想）
TS = (FX / "vptw_ts.xml").read_text()          # TC1725 台風(TS)
ENDED = (FX / "vptw_ended.xml").read_text()    # TC1725 温帯低気圧化
_VPTA_RAW = (FX / "vpta50_min.xml").read_text()  # TC2001（発表時刻は 2021 年のまま）
EXTRA = "https://www.data.jma.go.jp/developer/xml/feed/extra_l.xml"
OTHER = "https://www.data.jma.go.jp/developer/xml/feed/other_l.xml"
# 試験用の area.json。class20 4420100 の class15 を、確率の固定データにある 440020 にしてある（class15 が class10 より先に引かれることを確かめるため）
AREA = {"class20s": {"4420100": {"parent": "440020"}}, "class15s": {"440020": {"parent": "440010"}}}


def _iso(t: dt.datetime) -> str:
    return t.isoformat()


# the sample's own ReportDateTime is years old; rewrite it to one hour before NOW so it is not dropped as stale
VPTA = _VPTA_RAW.replace("2021-03-19T16:55:00+09:00", _iso(NOW - dt.timedelta(hours=1)))


def body(src: str, report: dt.datetime, event_id: str | None = None, center=None, fc0=None) -> str:
    """見本の報の、発表時刻・EventID・実況の中心・最初の予報の中心を書き換える。"""
    import re

    out = re.sub(r"<ReportDateTime>[^<]*</ReportDateTime>", f"<ReportDateTime>{_iso(report)}</ReportDateTime>", src)
    if event_id:
        out = re.sub(r"<EventID>[^<]*</EventID>", f"<EventID>{event_id}</EventID>", out)
    if center:
        out = out.replace("+25.5+125.5/", f"+{center[0]}+{center[1]}/")
    if fc0:
        out = out.replace("+25.7+125.1/", f"+{fc0[0]}+{fc0[1]}/")
    return out


class TyphoonFake:
    def __init__(self):
        self.items: list[tuple[str, str, str, str]] = []  # (feed url, product, url, body)
        self.updated: dict[str, str] = {}  # url -> feed updated (UTC)
        self.fail_feeds: set[str] = set()
        self.fail_bodies: set[str] = set()
        self.calls: list[str] = []
        self.n = 0

    def add(self, product: str, text: str, feed: str = EXTRA, when: dt.datetime = NOW) -> str:
        self.n += 1
        stamp = when.astimezone(dt.UTC).strftime("%Y%m%d%H%M%S")
        url = f"https://www.data.jma.go.jp/developer/xml/data/{stamp}_{self.n}_0_{product}_010000.xml"
        self.items.append((feed, product, url, text))
        self.updated[url] = when.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return url

    async def json(self, url):
        self.calls.append(url)
        assert url == AREA_URL, url
        return AREA

    async def text(self, url):
        self.calls.append(url)
        if url in (EXTRA, OTHER):
            if url in self.fail_feeds:
                raise OSError("down")
            entries = "".join(
                f"<entry><title>{p}</title><id>{u}</id><updated>{self.updated[u]}</updated>"
                f"<content type=\"text\">x</content></entry>"
                for f, p, u, _ in self.items if f == url)
            return f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'
        if url in self.fail_bodies:
            raise OSError("down")
        for _, _, u, t in self.items:
            if u == url:
                return t
        raise OSError(f"404 {url}")
