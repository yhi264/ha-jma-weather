from unittest.mock import patch

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import async_capture_events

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
        return await coord._async_update_data()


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
