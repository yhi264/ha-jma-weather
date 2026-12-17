from unittest.mock import patch

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.core import callback
from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.coordinator import JmaWarningCoordinator

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>気象警報・注意報（Ｒ０６）（集約通報）</title>
    <id>https://www.data.jma.go.jp/developer/xml/data/20260607T2050_0_VPWS50_010000.xml</id>
    <updated>2026-06-07T11:50:00Z</updated><content>x</content></entry>
</feed>"""
RDT = "2026-12-09T10:00:00+09:00"


def area(*codes):
    return {"warnings": [{"code": c, "name": c, "level": None, "status": "発表"} for c in codes],
            "report_datetime": RDT}


async def _fetch(url):
    return FEED if url.endswith("regular.xml") else "<x/>"


async def run(coord, result):
    with patch.object(coord, "_fetch_text", side_effect=_fetch), patch(
        "custom_components.jma_weather.coordinator.parse_warnings_r06", return_value=result
    ):
        data = await coord._async_update_data()
        coord.async_set_updated_data(data)
        return data


def make(hass):
    coord = JmaWarningCoordinator(hass, session=None, scan_interval=300)
    coord.register_area("4020300", "久留米市")
    return coord


async def test_first_fetch_silent(hass):
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    await run(coord, {"4020300": area("14")})
    await hass.async_block_till_done()
    assert events == []


async def test_issue_then_clear(hass):
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    await run(coord, {"4020300": area()})
    await run(coord, {"4020300": area("14")})
    await hass.async_block_till_done()
    assert len(events) == 1
    d = events[0].data
    assert d["change"] == "issued" and d["class20_code"] == "4020300"
    assert d["area_name"] == "久留米市" and d["group"] == "kaminari"
    await run(coord, {"4020300": area()})
    await hass.async_block_till_done()
    assert [e.data["change"] for e in events] == ["issued", "cleared"]


async def test_fetch_failure_keeps_previous(hass):
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    await run(coord, {"4020300": area("14")})
    with patch.object(coord, "_fetch_text", side_effect=Exception("net")):
        with pytest.raises(UpdateFailed):
            await coord._async_update_data()
    await run(coord, {"4020300": area("14")})
    await hass.async_block_till_done()
    assert events == []


async def test_new_area_first_fetch_silent(hass):
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    await run(coord, {"4020300": area()})
    await run(coord, {"4020300": area()})
    coord.register_area("4420600", "臼杵市")
    await run(coord, {"4020300": area(), "4420600": area("16")})
    await hass.async_block_till_done()
    assert events == []


async def test_unregister_forgets_area(hass):
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    await run(coord, {"4020300": area("14")})
    coord.unregister_area("4020300")
    coord.register_area("4020300", "久留米市")
    await run(coord, {"4020300": area()})
    await hass.async_block_till_done()
    assert events == []


async def test_stale_older_report_ignored(hass):
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    new = {"4020300": {**area("03"), "report_datetime": "2026-12-09T12:00:00+09:00"}}
    old = {"4020300": {**area("10"), "report_datetime": "2026-12-09T10:00:00+09:00"}}
    await run(coord, new)
    await run(coord, old)
    await run(coord, new)
    await hass.async_block_till_done()
    assert events == []


async def test_event_after_listeners(hass):
    """イベントは、状態の更新（リスナー）の後に流れる。"""
    seen = []
    coord = make(hass)

    def on_update():
        seen.append("listener")

    unsub = coord.async_add_listener(on_update)

    @callback
    def on_event(event):
        seen.append(("event", coord.data["4020300"]["warnings"][0]["code"]))

    hass.bus.async_listen("jma_weather_warning", on_event)
    with patch.object(coord, "_fetch_text", side_effect=_fetch):
        with patch("custom_components.jma_weather.coordinator.parse_warnings_r06",
                   return_value={"4020300": area()}):
            await coord.async_refresh()
        with patch("custom_components.jma_weather.coordinator.parse_warnings_r06",
                   return_value={"4020300": area("14")}):
            await coord.async_refresh()
    await hass.async_block_till_done()
    assert seen[-2:] == ["listener", ("event", "14")]
    unsub()
    await coord.async_shutdown()


async def test_unregister_during_fetch(hass):
    """取得の最中に地点を外しても、その地点の記録・結果・イベントが残らない（A3）。"""
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    await run(coord, {"4020300": area()})
    assert "4020300" in coord._last
    calls = []

    async def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            coord.unregister_area("4020300")
        return await _fetch(url)

    with patch.object(coord, "_fetch_text", side_effect=fetch), patch(
        "custom_components.jma_weather.coordinator.parse_warnings_r06",
        side_effect=lambda x, areas: {c: area("14") for c in areas},
    ):
        data = await coord._async_update_data()
    coord.async_set_updated_data(data)
    await hass.async_block_till_done()
    assert coord._pending_events == []
    assert "4020300" not in coord._last and "4020300" not in data and events == []


async def test_first_run_queue_empty(hass):
    """最初の回は比べず、待ち行列の分が後の回に漏れない。"""
    events = async_capture_events(hass, "jma_weather_warning")
    coord = make(hass)
    with patch.object(coord, "_fetch_text", side_effect=_fetch), patch(
        "custom_components.jma_weather.coordinator.parse_warnings_r06",
        return_value={"4020300": area("14")},
    ):
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert events == [] and coord._pending_events == []
        await coord.async_refresh()
        await hass.async_block_till_done()
    assert events == []
    await coord.async_shutdown()
