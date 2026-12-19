"""ライブ試験（気象庁の本物の API を読む試験）で、気象庁側の一時的な障害を見分ける。"""
import urllib.error

import aiohttp


def server_error_status(exc: BaseException) -> int | None:
    """Return the HTTP status if exc is a 5xx response from the server, else None."""
    if isinstance(exc, urllib.error.HTTPError):
        status = exc.code
    elif isinstance(exc, aiohttp.ClientResponseError):
        status = exc.status
    else:
        return None
    return status if 500 <= status <= 599 else None
