import datetime as dt
import pathlib
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.jma_weather.coordinator import JmaBosaiFeedCoordinator

FIX = pathlib.Path(__file__).parent / "fixtures"


def _text(name):
    return (FIX / name).read_text(encoding="utf-8")


async def test_bosai_coordinator_builds_states(hass):
    feed = _text("extra_min.xml")
    bodies = {
        "VPHW50": _text("tatsumaki_active.xml"),
        "VPFJ50": _text("fuken_kiroku.xml"),
    }

    async def fake_get_text(url: str) -> str:
        if url.endswith("extra.xml"):
            return feed
        for prod, body in bodies.items():
            if f"_{prod}_" in url:
                return body
        raise AssertionError(url)

    coord = JmaBosaiFeedCoordinator(
        hass, session=None, office_code="400000", class20_code="4020300",
        scan_interval=300,
    )
    fixed_now = dt.datetime(2026, 6, 7, 12, 40, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    with patch.object(coord, "_fetch_text", side_effect=fake_get_text), \
         patch.object(coord, "_now", return_value=fixed_now):
        data = await coord._async_update_data()
        coord.async_set_updated_data(data)

    assert "doshakei" not in data
    assert data["tatsumaki"]["active"] is True
    assert data["kirokuame"]["active"] is True


async def test_bosai_coordinator_feed_error_raises(hass):
    coord = JmaBosaiFeedCoordinator(
        hass, session=None, office_code="400000", class20_code="4020300",
        scan_interval=300,
    )
    with patch.object(coord, "_fetch_text", AsyncMock(side_effect=Exception("net"))):
        with pytest.raises(UpdateFailed):
            await coord._async_update_data()


def _sokuho_kiroku(rdt="2026-06-07T12:25:00+09:00"):
    return (_text("fuken_kiroku.xml")
            .replace("<Title>府県気象情報</Title>", "<Title>府県気象防災速報</Title>")
            .replace("福岡県記録的短時間大雨情報", "福岡県気象防災速報（記録的短時間大雨）")
            .replace("2026-06-07T12:20:00+09:00", rdt))


def _feed_with_sokuho():
    entry = """  <entry>
    <title>府県気象防災速報</title>
    <id>https://www.data.jma.go.jp/developer/xml/data/20260607T0325_0_VPBS50_400000.xml</id>
    <updated>2026-06-07T03:25:00Z</updated>
    <author><name>福岡管区気象台</name></author>
    <content type="text">福岡県気象防災速報</content>
  </entry>
"""
    feed = _text("extra_min.xml")
    i = feed.index("  <entry>")
    return feed[:i] + entry + feed[i:]


def _coord_with(hass, feed_ref, bodies):
    coord = JmaBosaiFeedCoordinator(
        hass, session=None, office_code="400000", class20_code="4020300",
        scan_interval=300, area_name="久留米市",
    )

    async def fake_get_text(url: str) -> str:
        if url.endswith("extra.xml"):
            return feed_ref["feed"]
        for prod, body in bodies.items():
            if f"_{prod}_" in url:
                return body
        raise AssertionError(url)

    coord._fetch_text = fake_get_text
    coord._feed_ttl = 0
    coord._now = lambda: dt.datetime(2026, 6, 7, 12, 40, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    return coord


async def test_kirokuame_from_sokuho(hass):
    from pytest_homeassistant.common import async_capture_events
    events = async_capture_events(hass, "jma_weather_info")
    bodies = {"VPHW50": _text("tatsumaki_active.xml"),
              "VPFJ50": _text("fuken_normal.xml"), "VPBS50": _sokuho_kiroku()}
    ref = {"feed": _text("extra_min.xml")}
    coord = _coord_with(hass, ref, bodies)
    await coord.async_refresh()
    assert coord.data["kirokuame"]["active"] is False
    ref["feed"] = _feed_with_sokuho()
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert coord.data["kirokuame"]["active"] is True
    assert coord.data["kirokuame"]["report_datetime"] == "2026-06-07T12:25:00+09:00"
    kiro = [e for e in events if e.data["kind"] == "kirokuame"]
    assert len(kiro) == 1


async def test_kirokuame_newer_wins(hass):
    bodies = {"VPHW50": _text("tatsumaki_active.xml"),
              "VPFJ50": _text("fuken_kiroku.xml"), "VPBS50": _sokuho_kiroku("2026-06-07T12:30:00+09:00")}
    coord = _coord_with(hass, {"feed": _feed_with_sokuho()}, bodies)
    await coord.async_refresh()
    assert coord.data["kirokuame"]["report_datetime"] == "2026-06-07T12:30:00+09:00"
    bodies["VPBS50"] = _sokuho_kiroku("2026-06-07T12:10:00+09:00")
    coord2 = _coord_with(hass, {"feed": _feed_with_sokuho()}, bodies)
    await coord2.async_refresh()
    assert coord2.data["kirokuame"]["report_datetime"] == "2026-06-07T12:20:00+09:00"


async def test_tatsumaki_regional_hold_until_valid(hass):
    """地点を対象にした報の期限内に、同じ府県の別の地域だけの報が来ても on を保ち、イベントは流さない。"""
    from homeassistant.core import callback

    osumi = _text("tatsumaki_osumi.xml")  # 21:36 発表、22:50 まで、垂水市を含む
    other = (_text("tatsumaki_tanegashima.xml")  # 種子島・屋久島地方だけ。時刻を後に動かす
             .replace("2026-12-13T21:23:00+09:00", "2026-12-13T22:00:00+09:00")
             .replace("2026-12-13T22:30:00+09:00", "2026-12-13T23:10:00+09:00"))
    state = {"body": osumi, "now": dt.datetime(2026, 12, 13, 21, 40, tzinfo=_JST)}

    async def fake_get_text(url: str) -> str:
        if url.endswith("extra.xml"):
            return "<feed/>"
        return state["body"]

    coord = JmaBosaiFeedCoordinator(
        hass, session=None, office_code="460100", class20_code="4621400", scan_interval=300,
    )
    events = []
    hass.bus.async_listen("jma_weather_info", callback(lambda e: events.append(e.data)))
    entries = [{"product": "VPHW50", "url": "https://x/20261213_0_VPHW50_460100.xml",
                "office": "460100", "updated": "x", "title": "", "content": ""}]
    M = "custom_components.jma_weather.coordinator."
    with patch(M + "parse_feed", return_value=entries), \
         patch.object(coord, "_fetch_text", side_effect=fake_get_text), \
         patch.object(coord, "_now", side_effect=lambda: state["now"]):
        coord._last = {}  # 2 回目以降と同じ扱い（最初の取得ではイベントを流さない）
        d1 = await coord._async_update_data()
        coord.async_set_updated_data(d1)
        assert d1["tatsumaki"]["active"] is True

        state.update(body=other, now=dt.datetime(2026, 12, 13, 22, 5, tzinfo=_JST))
        d2 = await coord._async_update_data()
        coord.async_set_updated_data(d2)
        assert d2["tatsumaki"]["active"] is True  # 21:36 の報が 22:50 まで有効
        assert d2["tatsumaki"]["report_datetime"] == "2026-12-13T21:36:00+09:00"

        state["now"] = dt.datetime(2026, 12, 13, 22, 55, tzinfo=_JST)
        d3 = await coord._async_update_data()
        coord.async_set_updated_data(d3)
        assert d3["tatsumaki"]["active"] is False  # 期限切れ。別の地域の報（23:10 まで）では on にしない
        await hass.async_block_till_done()

    kinds = [(e["kind"], e["report_datetime"]) for e in events]
    assert kinds == [("tatsumaki", "2026-12-13T21:36:00+09:00")]


_JST = dt.timezone(dt.timedelta(hours=9))


async def test_tatsumaki_other_region_no_hold_silent(hass):
    """別の地方の竜巻情報だけのとき、保持も報告日時もイベントも出さない（A1）。"""
    from pytest_homeassistant.common import async_capture_events

    feed = _text("extra_min.xml")

    async def fake_get_text(url: str) -> str:
        if url.endswith("extra.xml"):
            return feed
        if "_VPHW50_" in url:
            return _text("tatsumaki_tanegashima.xml")
        return _text("fuken_kiroku.xml")

    events = async_capture_events(hass, "jma_weather_info")
    coord = JmaBosaiFeedCoordinator(
        hass, session=None, office_code="400000", class20_code="4621400",
        scan_interval=300,
    )
    coord._last = {}
    fixed_now = dt.datetime(2026, 6, 7, 12, 40, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    with patch.object(coord, "_fetch_text", side_effect=fake_get_text), \
         patch.object(coord, "_now", return_value=fixed_now):
        d = await coord._async_update_data()
    coord.async_set_updated_data(d)
    await hass.async_block_till_done()
    assert d["tatsumaki"]["active"] is False
    assert d["tatsumaki"]["report_datetime"] == ""
    # 記録的短時間大雨の分は別。竜巻のイベントだけが無いことを見る
    assert [e for e in events if e.data["kind"] == "tatsumaki"] == []


class _Boom(dict):
    """bodies where a given product raises on fetch."""


def _coord_failing(hass, bodies, failing):
    coord = _coord_with(hass, {"feed": _feed_with_sokuho()}, bodies)
    inner = coord._fetch_text

    async def fetch(url):
        for prod in failing:
            if f"_{prod}_" in url:
                raise RuntimeError("boom")
        return await inner(url)

    coord._fetch_text = fetch
    return coord


async def test_sokuho_body_failure_keeps_tatsumaki(hass):
    bodies = {"VPHW50": _text("tatsumaki_active.xml"),
              "VPFJ50": _text("fuken_normal.xml"), "VPBS50": _sokuho_kiroku()}
    coord = _coord_failing(hass, bodies, {"VPBS50"})
    await coord.async_refresh()
    assert coord.last_update_success
    assert coord.data["tatsumaki"]["active"] is True
    assert coord.data["kirokuame"]["active"] is False


async def test_first_run_body_failure_succeeds_and_records_startup_missing(hass):
    bodies = {"VPHW50": _text("tatsumaki_active.xml"),
              "VPFJ50": _text("fuken_normal.xml"), "VPBS50": _sokuho_kiroku()}
    coord = _coord_failing(hass, bodies, {"VPBS50"})
    await coord.async_refresh()
    assert coord.last_update_success
    assert coord.data["kirokuame"]["active"] is False
    assert coord.data["kirokuame"]["report_datetime"] == ""
    assert coord.data["tatsumaki"]["active"] is True
    assert coord._last is not None
    assert coord._startup_missing == {"VPBS50": coord._now()}


async def test_body_failure_uses_cached_text_and_expires(hass):
    bodies = {"VPHW50": _text("tatsumaki_active.xml"), "VPFJ50": _text("fuken_kiroku.xml")}
    coord = _coord_with(hass, {"feed": _text("extra_min.xml")}, bodies)
    await coord.async_refresh()
    assert coord.data["kirokuame"]["active"] is True
    inner = coord._fetch_text

    async def fetch(url):
        if "_VPFJ50_" in url:
            raise RuntimeError("boom")
        return await inner(url)

    coord._fetch_text = fetch
    await coord.async_refresh()
    assert coord.last_update_success
    assert coord.data["kirokuame"]["active"] is True
    base = coord._now()
    coord._now = lambda: base + dt.timedelta(minutes=61)
    await coord.async_refresh()
    assert coord.last_update_success
    assert coord.data["kirokuame"]["active"] is False


async def test_kirokuame_once_across_formats(hass):
    from pytest_homeassistant.common import async_capture_events
    events = async_capture_events(hass, "jma_weather_info")
    bodies = {"VPHW50": _text("tatsumaki_active.xml"), "VPFJ50": _text("fuken_kiroku.xml")}
    ref = {"feed": _text("extra_min.xml")}
    coord = _coord_with(hass, ref, bodies)
    # first fetch is silent; start from a state without kirokuame
    bodies["VPFJ50"] = _text("fuken_normal.xml")
    await coord.async_refresh()
    bodies["VPFJ50"] = _text("fuken_kiroku.xml")
    await coord.async_refresh()
    bodies["VPBS50"] = _sokuho_kiroku("2026-06-07T12:25:00+09:00")
    ref["feed"] = _feed_with_sokuho()
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert len([e for e in events if e.data["kind"] == "kirokuame"]) == 1


async def test_first_run_body_failure_no_refire_after_restart(hass):
    """最初の回で本文が取れない（写しも無い）種類は、次に取れた回の再起動の前の報を流さない。"""
    from pytest_homeassistant.common import async_capture_events
    events = async_capture_events(hass, "jma_weather_info")
    bodies = {"VPHW50": _text("tatsumaki_active.xml"), "VPFJ50": _text("fuken_kiroku.xml")}
    ref = {"feed": _text("extra_min.xml")}
    coord = _coord_with(hass, ref, bodies)
    inner = coord._fetch_text
    state = {"fail": True}

    async def fetch(url):
        if state["fail"] and "_VPFJ50_" in url:
            raise RuntimeError("boom")
        return await inner(url)

    coord._fetch_text = fetch
    await coord.async_refresh()
    assert coord.last_update_success
    assert "VPFJ50" in coord._startup_missing
    state["fail"] = False
    await coord.async_refresh()
    assert coord.last_update_success
    assert coord.data["kirokuame"]["active"] is True
    assert "VPFJ50" not in coord._startup_missing
    await hass.async_block_till_done()
    assert [e for e in events if e.data["kind"] == "kirokuame"] == []
    # a genuinely new report afterwards still fires
    bodies["VPBS50"] = _sokuho_kiroku("2026-06-07T12:40:00+09:00")
    ref["feed"] = _feed_with_sokuho()
    coord._now = lambda: dt.datetime(2026, 6, 7, 12, 45, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert len([e for e in events if e.data["kind"] == "kirokuame"]) == 1


async def _tatsumaki_missing_at_startup(hass, first_now_hm):
    from pytest_homeassistant.common import async_capture_events
    events = async_capture_events(hass, "jma_weather_info")
    bodies = {"VPHW50": _text("tatsumaki_active.xml"), "VPFJ50": _text("fuken_normal.xml")}
    coord = _coord_with(hass, {"feed": _text("extra_min.xml")}, bodies)
    jst = dt.timezone(dt.timedelta(hours=9))
    inner = coord._fetch_text
    state = {"fail": True}

    async def fetch(url):
        if state["fail"] and "_VPHW50_" in url:
            raise RuntimeError("boom")
        return await inner(url)

    coord._fetch_text = fetch
    coord._now = lambda: dt.datetime(2026, 6, 7, *first_now_hm, tzinfo=jst)
    await coord.async_refresh()
    assert coord._startup_missing == {"VPHW50": coord._now()}
    state["fail"] = False
    coord._now = lambda: dt.datetime(2026, 6, 7, 12, 40, tzinfo=jst)
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert "VPHW50" not in coord._startup_missing
    return [e for e in events if e.data["kind"] == "tatsumaki"]


async def test_tatsumaki_missing_at_startup_old_report_suppressed(hass):
    # report 12:25 <= first run's now 12:40
    assert await _tatsumaki_missing_at_startup(hass, (12, 40)) == []


async def test_tatsumaki_missing_at_startup_report_after_first_run_fires(hass):
    # report 12:25 is later than the first run's now 12:10
    assert len(await _tatsumaki_missing_at_startup(hass, (12, 10))) == 1


async def test_startup_missing_does_not_affect_other_products(hass):
    from pytest_homeassistant.common import async_capture_events
    events = async_capture_events(hass, "jma_weather_info")
    bodies = {"VPHW50": _text("tatsumaki_active.xml"), "VPFJ50": _text("fuken_normal.xml"),
              "VPBS50": _sokuho_kiroku()}
    ref = {"feed": _text("extra_min.xml")}
    coord = _coord_with(hass, ref, bodies)
    inner = coord._fetch_text

    async def fetch(url):
        if "_VPHW50_" in url and not coord._startup_missing.get("done"):
            raise RuntimeError("boom")
        return await inner(url)

    coord._fetch_text = fetch
    await coord.async_refresh()
    assert set(coord._startup_missing) == {"VPHW50"}
    ref["feed"] = _feed_with_sokuho()  # VPBS50 report arrives (new, not missing at startup)
    await coord.async_refresh()  # VPHW50 still failing
    await hass.async_block_till_done()
    assert "VPHW50" in coord._startup_missing
    assert len([e for e in events if e.data["kind"] == "kirokuame"]) == 1
