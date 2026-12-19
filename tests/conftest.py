"""Pytest fixtures for jma_weather tests."""
import pathlib
import sys

import pytest

# custom_components/ を import パスに追加
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# patch の対象を、HA の試験用の custom_components より先にこのリポジトリのもので読み込んでおく
import custom_components.jma_weather.coordinator  # noqa: E402,F401


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """全テストでカスタム統合を有効化。"""
    yield


@pytest.fixture(autouse=True)
def no_forecast_network():
    """予報・アメダス・ナウキャスト・キキクルの取得をネットワークに出さない（各試験は _fetch_json を patch して材料を渡す）。"""
    from unittest.mock import patch

    async def _fail(*args, **kwargs):
        raise OSError("network disabled in tests")

    m = "custom_components.jma_weather.coordinator."
    with patch(m + "JmaForecastCoordinator._fetch_json", side_effect=_fail), patch(
        m + "JmaAmedasCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaAmedasCoordinator._fetch_text", side_effect=_fail), patch(
        m + "JmaNowcastCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaNowcastCoordinator._fetch_tile", side_effect=_fail), patch(
        m + "JmaKikikuruCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaKikikuruCoordinator._fetch_tile", side_effect=_fail), patch(
        m + "JmaTextCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaTextCoordinator._fetch_text", side_effect=_fail), patch(
        m + "JmaTyphoonCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaTyphoonCoordinator._fetch_text", side_effect=_fail), patch(
        m + "JmaVolcanoCoordinator._fetch_json", side_effect=_fail
    ), patch(m + "JmaVolcanoCoordinator._fetch_text", side_effect=_fail), patch(
        m + "JmaKozuiCoordinator._fetch_text", side_effect=_fail
    ):
        yield


@pytest.fixture
def setup_forecast_entry(hass):
    """東京（130000/130010）の地点を、予報の材料と固定の現在時刻で立ち上げる。"""
    import datetime as dt
    import json
    from unittest.mock import patch

    from homeassistant.helpers.update_coordinator import UpdateFailed
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.jma_weather.const import (
        CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_OFFICE, DOMAIN,
    )

    fx = pathlib.Path(__file__).parent / "fixtures"
    tables = {
        "forecast_area.json": json.loads((fx / "forecast_area_min.json").read_text()),
        "week_area.json": json.loads((fx / "week_area_min.json").read_text()),
    }
    fc = json.loads((fx / "forecast_130000.json").read_text())
    ov = json.loads((fx / "overview_130000.json").read_text())
    m = "custom_components.jma_weather.coordinator."
    warn = {"1310100": {"warnings": [], "count": 0, "summary": "なし", "has_special_warning": False,
                        "max_level": None, "report_datetime": "", "area_found": True}}

    async def _setup(now: dt.datetime):
        async def fetch(self, url):
            for k, v in tables.items():
                if url.endswith(k):
                    return v
            return ov if "overview_forecast" in url else fc

        entry = MockConfigEntry(
            domain=DOMAIN, title="JMA 千代田区", unique_id="1310100",
            data={CONF_OFFICE: "130000", CONF_CLASS20: "1310100",
                  CONF_CLASS10: "130010", CONF_AREA_NAME: "千代田区"},
        )
        entry.add_to_hass(hass)
        patches = [
            patch(m + "JmaWarningCoordinator._async_update_data", return_value=warn),
            patch(m + "JmaBosaiFeedCoordinator._async_update_data", side_effect=UpdateFailed("x")),
            patch(m + "JmaForecastCoordinator._fetch_json", fetch),
            patch(m + "JmaForecastCoordinator._now", lambda self: now),
        ]
        for p in patches:
            p.start()
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry, patches

    started = []

    async def wrapper(now):
        entry, patches = await _setup(now)
        started.extend(patches)
        return entry

    yield wrapper
    for p in started:
        p.stop()


@pytest.fixture
def setup_amedas_entry(hass):
    """大分市（440000/440010/4420100）の地点を、アメダスと予報の材料で立ち上げる。

    返す ctrl の "latest"・"points" を書き換えてから
    entry.runtime_data.amedas.async_refresh() を呼ぶと、次の観測として読まれる。
    """
    import datetime as dt
    import json
    import re
    from unittest.mock import patch

    from homeassistant.helpers.update_coordinator import UpdateFailed
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.jma_weather.const import (
        AMEDAS_TABLE_URL, CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_OFFICE, DOMAIN,
        FORECAST_AREA_URL,
    )

    fx = pathlib.Path(__file__).parent / "fixtures"
    load = lambda n: json.loads((fx / n).read_text())  # noqa: E731
    table, fa = load("amedastable_min.json"), load("forecast_area_min.json")
    wa, fc = load("week_area_min.json"), load("forecast_440000.json")
    jst = dt.timezone(dt.timedelta(hours=9))
    ctrl = {
        "latest": dt.datetime(2026, 12, 10, 0, 50, tzinfo=jst),
        "points": {(c, "20261210_00"): load(f"amedas_{c}_00.json")
                   for c in ("83216", "82306", "82182", "85106")},
    }
    m = "custom_components.jma_weather.coordinator."
    warn = {"4420100": {"warnings": [], "count": 0, "summary": "なし", "has_special_warning": False,
                        "max_level": None, "report_datetime": "", "area_found": True}}

    async def am_json(self, url):
        if url == AMEDAS_TABLE_URL:
            return table
        if url == FORECAST_AREA_URL:
            return fa
        mm = re.search(r"/point/(\d+)/(\d{8}_\d{2})\.json$", url)
        if mm and (mm.group(1), mm.group(2)) in ctrl["points"]:
            return ctrl["points"][(mm.group(1), mm.group(2))]
        raise OSError(f"404 {url}")

    async def am_text(self, url):
        return ctrl["latest"].isoformat()

    async def fc_json(self, url):
        if url == FORECAST_AREA_URL:
            return fa
        if url.endswith("week_area.json"):
            return wa
        if "overview_forecast" in url:
            raise OSError("no overview")
        return fc

    started = []

    async def _setup(now=None, options=None):
        now = now or ctrl["latest"]
        entry = MockConfigEntry(
            domain=DOMAIN, title="JMA 大分市", unique_id="4420100",
            data={CONF_OFFICE: "440000", CONF_CLASS20: "4420100",
                  CONF_CLASS10: "440010", CONF_AREA_NAME: "大分市"},
            options=options or {},
        )
        entry.add_to_hass(hass)
        patches = [
            patch(m + "JmaWarningCoordinator._async_update_data", return_value=warn),
            patch(m + "JmaBosaiFeedCoordinator._async_update_data", side_effect=UpdateFailed("x")),
            patch(m + "JmaForecastCoordinator._fetch_json", fc_json),
            patch(m + "JmaForecastCoordinator._now", lambda self: now),
            patch(m + "JmaAmedasCoordinator._fetch_json", am_json),
            patch(m + "JmaAmedasCoordinator._fetch_text", am_text),
            patch(m + "JmaAmedasCoordinator._now", lambda self: now),
        ]
        for p in patches:
            p.start()
        started.extend(patches)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry, ctrl

    yield _setup
    for p in started:
        p.stop()


@pytest.fixture
def setup_nowcast_entry(hass):
    """大分市（4420100）の地点を、ナウキャストの偽の気象庁で立ち上げる（座標は大分市役所付近）。

    返す fake の rain・thunder・nd などを書き換え、fake.step() の後に
    entry.runtime_data.nowcast.async_refresh() を呼ぶと、次の basetime として読まれる。
    """
    import datetime as dt
    from unittest.mock import patch

    from homeassistant.helpers.update_coordinator import UpdateFailed
    from nowcast_fake import OITA, Fake
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.jma_weather.const import (
        CONF_AREA_NAME, CONF_CLASS10, CONF_CLASS20, CONF_OFFICE, DOMAIN,
    )

    fake = Fake(OITA)
    jst = dt.timezone(dt.timedelta(hours=9))
    m = "custom_components.jma_weather.coordinator."
    warn = {"4420100": {"warnings": [], "count": 0, "summary": "なし", "has_special_warning": False,
                        "max_level": None, "report_datetime": "", "area_found": True}}

    async def nc_json(self, url):
        return await fake.json(url)

    async def nc_tile(self, url):
        return await fake.tile(url)

    started = []

    async def _setup(options=None):
        opts = {"nowcast_custom_location": True,
                "nowcast_location": {"latitude": OITA[0], "longitude": OITA[1]}}
        opts.update(options or {})
        entry = MockConfigEntry(
            domain=DOMAIN, title="JMA 大分市", unique_id="4420100",
            data={CONF_OFFICE: "440000", CONF_CLASS20: "4420100",
                  CONF_CLASS10: "440010", CONF_AREA_NAME: "大分市"},
            options=opts,
        )
        entry.add_to_hass(hass)
        patches = [
            patch(m + "JmaWarningCoordinator._async_update_data", return_value=warn),
            patch(m + "JmaBosaiFeedCoordinator._async_update_data", side_effect=UpdateFailed("x")),
            patch(m + "JmaNowcastCoordinator._fetch_json", nc_json),
            patch(m + "JmaNowcastCoordinator._fetch_tile", nc_tile),
            patch(m + "NOWCAST_TIMES_TTL", 0),  # tests do not advance time.monotonic
            patch(m + "JmaNowcastCoordinator._now",
                  lambda self: fake.base.astimezone(jst) + dt.timedelta(minutes=2)),
        ]
        for p in patches:
            p.start()
        started.extend(patches)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry, fake

    yield _setup
    for p in started:
        p.stop()


@pytest.fixture
def setup_kikikuru_entry(hass, setup_nowcast_entry):
    """大分市（4420100）を、キキクルの偽の気象庁で立ち上げる（座標はナウキャストのオプションの大分市役所付近）。

    返す kfake の land・flood・river などを書き換え、kfake.base を進めてから
    entry.runtime_data.kikikuru.async_refresh() を呼ぶと、次の basetime として読まれる。
    """
    import datetime as dt
    from unittest.mock import patch

    from kikikuru_fake import KikikuruFake

    kfake = KikikuruFake()
    jst = dt.timezone(dt.timedelta(hours=9))
    m = "custom_components.jma_weather.coordinator."

    async def k_json(self, url):
        return await kfake.json(url)

    async def k_tile(self, url):
        return await kfake.tile(url)

    patches = [
        patch(m + "JmaKikikuruCoordinator._fetch_json", k_json),
        patch(m + "JmaKikikuruCoordinator._fetch_tile", k_tile),
        patch(m + "KIKIKURU_TIMES_TTL", 0),  # tests do not advance time.monotonic
        patch(m + "JmaKikikuruCoordinator._now",
              lambda self: kfake.base.astimezone(jst) + dt.timedelta(minutes=3)),
    ]

    async def _setup(options=None):
        for p in patches:
            p.start()
        entry, _ = await setup_nowcast_entry(options)
        return entry, kfake

    yield _setup
    for p in patches:
        p.stop()


@pytest.fixture
def setup_text_entry(hass, setup_nowcast_entry):
    """大分市（4420100、一次細分 440010）を、文章の気象情報の偽の気象庁で立ち上げる。

    返す tfake の rows を書き換え、tnow["now"] を進めてから entry.runtime_data.text.async_refresh() を呼ぶ。
    """
    from unittest.mock import patch

    from text_fake import NOW, TextFake

    tfake = TextFake()
    tnow = {"now": NOW}
    m = "custom_components.jma_weather.coordinator."

    async def t_json(self, url):
        return await tfake.json(url)

    async def t_text(self, url):
        return await tfake.text(url)

    patches = [
        patch(m + "JmaTextCoordinator._fetch_json", t_json),
        patch(m + "JmaTextCoordinator._fetch_text", t_text),
        patch(m + "JmaTextCoordinator._now", lambda self: tnow["now"]),
        patch(m + "TEXT_INDEX_TTL", 0.0),
    ]

    async def _setup(options=None):
        for p in patches:
            p.start()
        entry, _ = await setup_nowcast_entry(options)
        return entry, tfake, tnow

    yield _setup
    for p in patches:
        p.stop()


@pytest.fixture
def setup_typhoon_entry(hass, setup_nowcast_entry):
    """大分市（4420100、座標は大分市役所付近）を、台風の偽の気象庁で立ち上げる。

    返す yfake に報を add し、ynow["now"] を進めてから entry.runtime_data.typhoon.async_refresh() を呼ぶ。
    """
    from unittest.mock import patch

    from typhoon_fake import NOW, TyphoonFake

    yfake = TyphoonFake()
    ynow = {"now": NOW}
    m = "custom_components.jma_weather.coordinator."

    async def y_json(self, url):
        return await yfake.json(url)

    async def y_text(self, url):
        return await yfake.text(url)

    patches = [
        patch(m + "JmaTyphoonCoordinator._fetch_json", y_json),
        patch(m + "JmaTyphoonCoordinator._fetch_text", y_text),
        patch(m + "JmaTyphoonCoordinator._now", lambda self: ynow["now"]),
        patch(m + "FEED_TTL", 0.0),
    ]

    async def _setup(options=None):
        for p in patches:
            p.start()
        entry, _ = await setup_nowcast_entry(options)
        return entry, yfake, ynow

    yield _setup
    for p in patches:
        p.stop()


@pytest.fixture
def setup_volcano_entry(hass, setup_nowcast_entry):
    """大分市（4420100、座標は大分市役所付近）を、火山の偽の気象庁で立ち上げる。"""
    from unittest.mock import patch

    from volcano_fake import NOW, VolcanoFake

    vfake = VolcanoFake()
    vnow = {"now": NOW}
    m = "custom_components.jma_weather.coordinator."

    async def v_json(self, url):
        return await vfake.json(url)

    async def v_text(self, url):
        return await vfake.text(url)

    patches = [
        patch(m + "JmaVolcanoCoordinator._fetch_json", v_json),
        patch(m + "JmaVolcanoCoordinator._fetch_text", v_text),
        patch(m + "JmaVolcanoCoordinator._now", lambda self: vnow["now"]),
        patch(m + "VOLCANO_TTL", 0.0),
        patch(m + "FEED_TTL", 0.0),
    ]

    async def _setup(options=None):
        for p in patches:
            p.start()
        entry, _ = await setup_nowcast_entry(options)
        return entry, vfake, vnow

    yield _setup
    for p in patches:
        p.stop()


@pytest.fixture
def setup_kozui_entry(hass, setup_nowcast_entry):
    """大分市（4420100、office 440000）を、指定河川洪水予報の偽の気象庁で立ち上げる。"""
    from unittest.mock import patch

    from kozui_fake import NOW, KozuiFake

    kfake = KozuiFake()
    know = {"now": NOW}
    m = "custom_components.jma_weather.coordinator."

    async def k_text(self, url):
        return await kfake.text(url)

    patches = [
        patch(m + "JmaKozuiCoordinator._fetch_text", k_text),
        patch(m + "JmaKozuiCoordinator._now", lambda self: know["now"]),
        patch(m + "FEED_TTL", 0.0),
    ]

    async def _setup(options=None):
        for p in patches:
            p.start()
        entry, _ = await setup_nowcast_entry(options)
        return entry, kfake, know

    yield _setup
    for p in patches:
        p.stop()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """ライブ試験で気象庁が 5xx を返したときは、失敗ではなく skip にする（こちらの不具合ではないため）。"""
    from live_skip import server_error_status

    try:
        return (yield)
    except Exception as exc:
        status = server_error_status(exc)
        if status is None or not item.path.name.endswith("_live.py"):
            raise
        pytest.skip(f"JMA server error {status} (transient, not a test failure)")
