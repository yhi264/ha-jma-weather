"""ライブ試験の 5xx を skip にする判定の試験。"""
import io
import urllib.error

import aiohttp
from live_skip import server_error_status


def _http_error(code):
    return urllib.error.HTTPError("https://example.invalid/", code, "x", {}, io.BytesIO())


def _client_error(status):
    return aiohttp.ClientResponseError(None, (), status=status)


def test_urllib_5xx_is_server_error():
    assert server_error_status(_http_error(500)) == 500
    assert server_error_status(_http_error(503)) == 503


def test_aiohttp_5xx_is_server_error():
    assert server_error_status(_client_error(502)) == 502


def test_4xx_and_other_errors_are_not_skipped():
    assert server_error_status(_http_error(404)) is None
    assert server_error_status(_client_error(400)) is None
    assert server_error_status(ValueError("bad json")) is None
    assert server_error_status(TimeoutError()) is None
