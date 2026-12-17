"""指定河川洪水予報の試験用の偽の気象庁（extra.xml・extra_l.xml・電文）。電文は 12/6 の本番の写し。"""
import datetime as dt
import pathlib

FX = pathlib.Path(__file__).parent / "fixtures"
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 7, 1, 0, tzinfo=JST)  # 筑後川の解除（00:20）の後
SHORT = "https://www.data.jma.go.jp/developer/xml/feed/extra.xml"
LONG = "https://www.data.jma.go.jp/developer/xml/feed/extra_l.xml"
ROKKAKU = "890904000100"
CHIKUGO = "890906000104"


def read(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


def rewrite(text: str, **kw) -> str:
    """電文の一部を書き換える。rdt=ISO 文字列, serial=int, info_type=str, kind=(code, name), drop_offices=True（府県予報区等の欄を削る）。"""
    import re

    if "rdt" in kw:
        text = re.sub(r"<ReportDateTime>[^<]*</ReportDateTime>", f"<ReportDateTime>{kw['rdt']}</ReportDateTime>", text)
    if "serial" in kw:
        text = re.sub(r"<Serial>[^<]*</Serial>", f"<Serial>{kw['serial']}</Serial>", text)
    if "info_type" in kw:
        text = re.sub(r"<InfoType>[^<]*</InfoType>", f"<InfoType>{kw['info_type']}</InfoType>", text)
    if kw.get("drop_offices"):  # synthetic: a bulletin without the prefecture-area information block
        text = re.sub(r'<Information type="指定河川洪水予報（府県予報区等）">.*?</Information>', "", text, flags=re.S)
    if "kind" in kw:
        code, name = kw["kind"]
        text = re.sub(r"(<Kind>\s*<Name>)[^<]*(</Name>\s*<Code>)[^<]*(</Code>)", rf"\g<1>{name}\g<2>{code}\g<3>", text)
    return text


class KozuiFake:
    def __init__(self):
        self.items: list[tuple[str, dt.datetime, str]] = []  # (url, feed updated, body)
        self.short_from: dt.datetime | None = None  # items older than this are only in the long feed
        self.fail_feed = False
        self.fail_bodies: set[str] = set()
        self.calls: list[str] = []
        self.n = 0

    def add(self, name: str | None = None, when: dt.datetime = NOW, office: str = "400000",
            text: str | None = None, product: str = "VXKO54") -> str:
        self.n += 1
        url = f"https://www.data.jma.go.jp/developer/xml/data/20261206000000_{self.n}_0_{product}_{office}.xml"
        self.items.append((url, when, text if text is not None else read(name)))
        return url

    def _feed(self, items) -> str:
        entries = "".join(
            f"<entry><title>指定河川洪水予報</title><id>{u}</id>"
            f"<updated>{w.astimezone(dt.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}</updated>"
            f"<content type=\"text\">x</content></entry>"
            for u, w, _ in sorted(items, key=lambda i: i[1], reverse=True))
        return f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'

    async def text(self, url):
        self.calls.append(url)
        if url in (SHORT, LONG):
            if self.fail_feed:
                raise OSError("down")
            if url == SHORT and self.short_from is not None:
                return self._feed([i for i in self.items if i[1] >= self.short_from])
            return self._feed(self.items)
        if url in self.fail_bodies:
            raise OSError("down")
        for u, _, t in self.items:
            if u == url:
                return t
        raise OSError(f"404 {url}")
