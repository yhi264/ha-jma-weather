import pathlib
import threading
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.jma_weather import coordinator as coordinator_mod
from custom_components.jma_weather.coordinator import JmaWarningCoordinator

FIX = pathlib.Path(__file__).parent / "fixtures"
XML = (FIX / "warning_shuyaku_min.xml").read_text(encoding="utf-8")

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>気象警報・注意報（Ｒ０６）（集約通報）</title>
    <id>https://www.data.jma.go.jp/developer/xml/data/20260607T2050_0_VPWS50_010000.xml</id>
    <updated>2026-06-07T11:50:00Z</updated><content>x</content></entry>
</feed>"""


async def test_coordinator_parses_registered_areas(hass):
    coord = JmaWarningCoordinator(hass, session=None, scan_interval=300)
    coord.register_area("4020300")
    coord.register_area("4420600")

    async def fake_fetch(url):
        return FEED if url.endswith("regular.xml") else XML

    with patch.object(coord, "_fetch_text", side_effect=fake_fetch):
        data = await coord._async_update_data()
        coord.async_set_updated_data(data)
    assert data["4020300"]["count"] == 2
    assert data["4420600"]["warnings"][0]["code"] == "16"
    assert "4720100" not in data


async def test_coordinator_feed_error(hass):
    coord = JmaWarningCoordinator(hass, session=None, scan_interval=300)
    coord.register_area("4020300")
    with patch.object(coord, "_fetch_text", AsyncMock(side_effect=Exception("net"))):
        with pytest.raises(UpdateFailed):
            await coord._async_update_data()


def test_register_unregister(hass):
    coord = JmaWarningCoordinator(hass, session=None, scan_interval=300)
    coord.register_area("4020300")
    assert coord.has_areas() is True
    coord.unregister_area("4020300")
    assert coord.has_areas() is False


async def _fake_fetch(url):
    return FEED if url.endswith("regular.xml") else XML


async def test_xml_is_parsed_off_the_event_loop(hass):
    """全国の電文（1.4 MB）とフィードの解析でイベントループを止めない。"""
    coord = JmaWarningCoordinator(hass, session=None, scan_interval=300)
    coord.register_area("4020300")
    threads: dict[str, int] = {}

    def spy(name):
        real = getattr(coordinator_mod, name)

        def wrapped(*args):
            threads[name] = threading.get_ident()
            return real(*args)
        return patch.object(coordinator_mod, name, wrapped)

    with patch.object(coord, "_fetch_text", side_effect=_fake_fetch), \
         spy("parse_feed"), spy("parse_warnings_r06"):
        await coord._async_update_data()
    assert set(threads) == {"parse_feed", "parse_warnings_r06"}
    assert threading.get_ident() not in threads.values()


async def test_areas_changed_while_parsing(hass):
    """解析の間に外れた地点は残さず、足された地点の結果（別の更新で取れたもの）は消さない。"""
    coord = JmaWarningCoordinator(hass, session=None, scan_interval=300)
    coord.register_area("4020300")
    coord.register_area("4720100")
    real = coordinator_mod.parse_warnings_r06
    newer = real(XML, {"4420600"})["4420600"]

    def parse(xml_text, areas):
        result = real(xml_text, areas)
        # another entry is unloaded, and one more is set up and refreshed, before this parse returns
        coord.unregister_area("4720100")
        coord.register_area("4420600")
        coord._last["4420600"] = newer
        return result

    with patch.object(coord, "_fetch_text", side_effect=_fake_fetch), \
         patch.object(coordinator_mod, "parse_warnings_r06", parse):
        data = await coord._async_update_data()
    assert set(data) == {"4020300", "4420600"}
    assert data["4420600"] == newer
    assert set(coord._last) == {"4020300", "4420600"}
