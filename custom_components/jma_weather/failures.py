"""連続した失敗の数え方（警告は 1 度だけ、あきらめる回数も決められる）。"""
from __future__ import annotations

import logging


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
