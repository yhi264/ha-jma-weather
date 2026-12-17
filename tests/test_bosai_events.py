import pathlib
from unittest.mock import patch

from pytest_homeassistant.common import async_capture_events

from custom_components.jma_weather.coordinator import JmaBosaiFeedCoordinator

FIX = pathlib.Path(__file__).parent / "fixtures"
FEED = (FIX / "extra_min.xml").read_text(encoding="utf-8")
M = "custom_components.jma_weather.coordinator."


def tatsu(rdt, info_type, active):
    return {"active": active, "info_type": info_type, "report_datetime": rdt,
            "headline": "h", "valid_until": "", "target_areas": [], "targets_area": None}


EMPTY = {"active": False, "info_type": "", "report_datetime": "", "headline": ""}


async def run(coord, tatsu_result):
    async def fetch(url):
        return FEED if url.endswith("extra.xml") else "<x/>"

    with patch.object(coord, "_fetch_text", side_effect=fetch), \
         patch(M + "parse_tatsumaki", return_value=tatsu_result), \
         patch(M + "parse_kirokuame", return_value=dict(EMPTY)):
        data = await coord._async_update_data()
        coord.async_set_updated_data(data)
        return data


def make(hass):
    return JmaBosaiFeedCoordinator(
        hass, session=None, office_code="400000", class20_code="4020300",
        scan_interval=300, area_name="久留米市",
    )


async def test_bosai_first_fetch_silent(hass):
    events = async_capture_events(hass, "jma_weather_info")
    await run(make(hass), tatsu("2026-12-09T10:00:00+09:00", "発表", True))
    await hass.async_block_till_done()
    assert events == []


async def test_bosai_new_tatsumaki_event(hass):
    events = async_capture_events(hass, "jma_weather_info")
    coord = make(hass)
    await run(coord, tatsu("", "", False))
    await run(coord, tatsu("2026-12-09T10:00:00+09:00", "発表", True))
    await hass.async_block_till_done()
    assert len(events) == 1
    d = events[0].data
    assert d["kind"] == "tatsumaki" and d["active"] is True
    assert d["class20_code"] == "4020300" and d["area_name"] == "久留米市"


async def test_bosai_cleared_event(hass):
    events = async_capture_events(hass, "jma_weather_info")
    coord = make(hass)
    await run(coord, tatsu("2026-12-09T10:00:00+09:00", "発表", True))
    await run(coord, tatsu("2026-12-09T12:00:00+09:00", "解除", False))
    await hass.async_block_till_done()
    assert len(events) == 1 and events[0].data["active"] is False
