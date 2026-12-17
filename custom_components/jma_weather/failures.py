"""連続した失敗の数え方（警告は 1 度だけ、あきらめる回数も決められる）。"""
from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET

import aiohttp
from homeassistant.core import HomeAssistant

from .const import DOMAIN

# a report that cannot be parsed will never parse (permanent); a fetch error may pass (retry)
PARSE_ERRORS = (ET.ParseError, ValueError, KeyError, TypeError, IndexError)
FETCH_ERRORS = (aiohttp.ClientError, asyncio.TimeoutError, OSError)
BAD_REPORT_TRIES = 2


class FailureLog:
    """キーごとに連続の失敗を数える。ログには場所を出さない（what は電文のファイル名・見出し）。"""

    def __init__(self, logger: logging.Logger, warn_after: int, give_up_after: int | None) -> None:
        self._logger = logger
        self._warn_after = warn_after
        self._give_up_after = give_up_after
        self._counts: dict[str, int] = {}

    def failed(self, key: str, what: str) -> bool:
        """失敗を 1 回数える。warn_after 回目に 1 度だけ警告し、give_up_after に達したら True。"""
        n = self._counts.get(key, 0) + 1
        self._counts[key] = n
        if n == self._warn_after:
            self._logger.warning("%s の取得が %d 回続けて失敗しています", what, n)
        return self._give_up_after is not None and n >= self._give_up_after

    def ok(self, key: str) -> None:
        """成功したので数え直す。"""
        self._counts.pop(key, None)

    def prune(self, keep: set[str]) -> None:
        """keep に無いキーの数を捨てる。"""
        for k in [k for k in self._counts if k not in keep]:
            del self._counts[k]


def is_bad_report(hass: HomeAssistant, url: str) -> bool:
    """解析に繰り返し失敗して、もう取らない報か（台風・火山で共有）。"""
    return url in hass.data.setdefault(DOMAIN, {}).setdefault("bad_reports", set())


def note_parse_failure(hass: HomeAssistant, logger: logging.Logger, url: str, what: str) -> bool:
    """解析の失敗を URL ごとに数える。BAD_REPORT_TRIES 回目で bad_reports に入れ、警告を 1 度だけ出して True。

    what は電文のファイル名（場所は出さない）。台風・火山の両方から呼ぶ。
    """
    data = hass.data.setdefault(DOMAIN, {})
    counts: dict[str, int] = data.setdefault("bad_report_counts", {})
    n = counts.get(url, 0) + 1
    counts[url] = n
    if n < BAD_REPORT_TRIES:
        return False
    data.setdefault("bad_reports", set()).add(url)
    counts.pop(url, None)
    logger.warning("電文 %s を解析できません。以後は取りません", what)
    return True


def prune_bad_reports(hass: HomeAssistant, live: set[str], kind: re.Pattern[str]) -> None:
    """kind に当たる（ファイル名を search する）URL のうち、フィードから消えたものを bad_reports と数えから捨てる。"""
    data = hass.data.setdefault(DOMAIN, {})
    bad: set[str] = data.setdefault("bad_reports", set())
    counts: dict[str, int] = data.setdefault("bad_report_counts", {})
    for url in [u for u in (*bad, *counts) if u not in live and kind.search(u.rsplit("/", 1)[-1])]:
        bad.discard(url)
        counts.pop(url, None)
