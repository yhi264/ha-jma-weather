"""Constants for the JMA Weather integration."""
from __future__ import annotations

import re

DOMAIN = "jma_weather"

DEFAULT_SCAN_INTERVAL = 300  # 秒（警報）

# config entry / options キー
CONF_OFFICE = "office_code"
CONF_CLASS20 = "class20_code"
CONF_CLASS10 = "class10_code"
CONF_AREA_NAME = "area_name"
CONF_LATITUDE = "latitude"
CONF_LONGITUDE = "longitude"
CONF_SCAN_INTERVAL = "scan_interval"

# 区分（レベル）
LEVEL_SPECIAL = "特別警報"
LEVEL_WARNING = "警報"
LEVEL_ADVISORY = "注意報"

# JMA 警報コード → (名称, 区分, 現象グループ)
# 出典: 気象庁 防災情報XML/warning.json コード定義
WARNING_CODES: dict[str, tuple[str, str, str]] = {
    # 特別警報
    "32": ("暴風雪特別警報", LEVEL_SPECIAL, "boufuusetsu"),
    "33": ("大雨特別警報", LEVEL_SPECIAL, "ooame"),
    "35": ("暴風特別警報", LEVEL_SPECIAL, "boufuu"),
    "36": ("大雪特別警報", LEVEL_SPECIAL, "ooyuki"),
    "37": ("波浪特別警報", LEVEL_SPECIAL, "nami"),
    "38": ("高潮特別警報", LEVEL_SPECIAL, "takashio"),
    "39": ("レベル５土砂災害特別警報", LEVEL_SPECIAL, "dosha"),
    # 危険警報（レベル４）。区分は警報とし、順位は level で付ける
    "43": ("レベル４大雨危険警報", LEVEL_WARNING, "ooame"),
    "48": ("レベル４高潮危険警報", LEVEL_WARNING, "takashio"),
    "49": ("レベル４土砂災害危険警報", LEVEL_WARNING, "dosha"),
    # 警報
    "02": ("暴風雪警報", LEVEL_WARNING, "boufuusetsu"),
    "03": ("大雨警報", LEVEL_WARNING, "ooame"),
    "04": ("洪水警報", LEVEL_WARNING, "kozui"),
    "05": ("暴風警報", LEVEL_WARNING, "boufuu"),
    "06": ("大雪警報", LEVEL_WARNING, "ooyuki"),
    "07": ("波浪警報", LEVEL_WARNING, "nami"),
    "08": ("高潮警報", LEVEL_WARNING, "takashio"),
    "09": ("レベル３土砂災害警報", LEVEL_WARNING, "dosha"),
    # 注意報
    "10": ("大雨注意報", LEVEL_ADVISORY, "ooame"),
    "12": ("大雪注意報", LEVEL_ADVISORY, "ooyuki"),
    "13": ("風雪注意報", LEVEL_ADVISORY, "fuusetsu"),
    "14": ("雷注意報", LEVEL_ADVISORY, "kaminari"),
    "15": ("強風注意報", LEVEL_ADVISORY, "kyoufuu"),
    "16": ("波浪注意報", LEVEL_ADVISORY, "nami"),
    "17": ("融雪注意報", LEVEL_ADVISORY, "yuusetsu"),
    "18": ("洪水注意報", LEVEL_ADVISORY, "kozui"),
    "19": ("高潮注意報", LEVEL_ADVISORY, "takashio"),
    "20": ("濃霧注意報", LEVEL_ADVISORY, "noumu"),
    "21": ("乾燥注意報", LEVEL_ADVISORY, "kansou"),
    "22": ("なだれ注意報", LEVEL_ADVISORY, "nadare"),
    "23": ("低温注意報", LEVEL_ADVISORY, "teion"),
    "24": ("霜注意報", LEVEL_ADVISORY, "shimo"),
    "25": ("着氷注意報", LEVEL_ADVISORY, "chakuhyou"),
    "26": ("着雪注意報", LEVEL_ADVISORY, "chakusetsu"),
    "27": ("その他の注意報", LEVEL_ADVISORY, "unknown"),
    "29": ("レベル２土砂災害注意報", LEVEL_ADVISORY, "dosha"),
}


def code_info(code: str) -> tuple[str, str, str]:
    """コードから (名称, 区分, 現象グループ) を返す。未知コードは安全側に処理。"""
    return WARNING_CODES.get(code, (f"不明な警報({code})", LEVEL_ADVISORY, "unknown"))


def kind_of(code: str, name: str = "") -> str:
    """区分（特別警報・警報・注意報）。表に無いコードは名前から決める。"""
    if code in WARNING_CODES:
        return WARNING_CODES[code][1]
    if "特別警報" in name:
        return LEVEL_SPECIAL
    if "警報" in name:
        return LEVEL_WARNING
    return LEVEL_ADVISORY


def phenomenon_of(code: str, name: str = "") -> str:
    """現象グループ。表に無いコードでも、名前に「土砂災害」を含めば dosha。"""
    if code in WARNING_CODES:
        return WARNING_CODES[code][2]
    if "土砂災害" in name:
        return "dosha"
    return "unknown"


# 現象グループ（binary_sensor 1個 = 1現象）。codes はそのグループに属する全コード。
# tokubetsu は「特別警報が出ているか」を横断集約する特殊グループ。
PHENOMENA: list[dict] = [
    {"group": "kaminari", "name": "雷", "codes": ["14"], "enabled_default": True},
    {"group": "ooame", "name": "大雨", "codes": ["10", "03", "43", "33"], "enabled_default": True},
    {"group": "kozui", "name": "洪水", "codes": ["18", "04"], "enabled_default": True},
    {"group": "boufuu", "name": "暴風", "codes": ["05", "35"], "enabled_default": True},
    {"group": "boufuusetsu", "name": "暴風雪", "codes": ["02", "32"], "enabled_default": True},
    {"group": "ooyuki", "name": "大雪", "codes": ["12", "06", "36"], "enabled_default": True},
    {"group": "nami", "name": "波浪", "codes": ["16", "07", "37"], "enabled_default": True},
    {"group": "takashio", "name": "高潮", "codes": ["19", "08", "48", "38"], "enabled_default": True},
    {"group": "kyoufuu", "name": "強風", "codes": ["15"], "enabled_default": True},
    {"group": "noumu", "name": "濃霧", "codes": ["20"], "enabled_default": True},
    {"group": "dosha", "name": "土砂災害", "codes": ["29", "09", "49", "39"], "enabled_default": True},
    {"group": "tokubetsu", "name": "特別警報", "codes": ["32", "33", "35", "36", "37", "38", "39"], "enabled_default": True},
    # 全種別を既定で有効（不要なものは HA のエンティティ設定で個別に無効化可能）
    {"group": "fuusetsu", "name": "風雪", "codes": ["13"], "enabled_default": True},
    {"group": "kansou", "name": "乾燥", "codes": ["21"], "enabled_default": True},
    {"group": "nadare", "name": "なだれ", "codes": ["22"], "enabled_default": True},
    {"group": "teion", "name": "低温", "codes": ["23"], "enabled_default": True},
    {"group": "shimo", "name": "霜", "codes": ["24"], "enabled_default": True},
    {"group": "chakuhyou", "name": "着氷", "codes": ["25"], "enabled_default": True},
    {"group": "chakusetsu", "name": "着雪", "codes": ["26"], "enabled_default": True},
    {"group": "yuusetsu", "name": "融雪", "codes": ["17"], "enabled_default": True},
]

# --- Phase 2b: 防災気象情報 ---
# 共有のフィード（防災・洪水・台風・火山が同じ取得を使う）
FEED_EXTRA_URL = "https://www.data.jma.go.jp/developer/xml/feed/extra.xml"
FEED_EXTRA_LONG_URL = "https://www.data.jma.go.jp/developer/xml/feed/extra_l.xml"
FEED_TTL = 60.0
BOSAI_FEED_URL = FEED_EXTRA_URL

PRODUCT_TATSUMAKI = "VPHW50"   # 竜巻注意情報
PRODUCT_TATSUMAKI_WITNESS = "VPHW51"  # 竜巻注意情報（目撃情報付き）。VPHW50 と同じ枠で扱う
PRODUCT_FUKEN = "VPFJ50"       # 府県気象情報（記録的短時間大雨情報を含む。旧形式）
PRODUCT_SOKUHO = "VPBS50"      # 府県気象防災速報（新形式。線状降水帯・記録的短時間大雨など）
# 土砂災害警戒情報（VXWW50）は 0.12.0 で外した（警報の dosha と重なる）
BOSAI_PRODUCTS = (PRODUCT_TATSUMAKI, PRODUCT_FUKEN, PRODUCT_SOKUHO)

# 取消電文の無い瞬間情報の失効秒数
TATSUMAKI_FALLBACK_VALID_SEC = 3600  # ValidDateTime 欠落時のフォールバック
KIROKU_AME_VALID_SEC = 3600          # 記録的短時間大雨情報の自動失効
KIROKU_DEDUP_SEC = 600               # 新旧の形式で同じ記録的短時間大雨を 1 回にまとめる発表時刻の差

# --- Phase 2a-v2: 警報・注意報 R06 集約通報 ---
WARNING_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/regular.xml"
PRODUCT_SHUYAKU = "VPWS50"  # 気象警報・注意報（R06）集約通報（全国・市町村粒度・レベル付き）

# HA イベント型
EVENT_WARNING = "jma_weather_warning"
EVENT_INFO = "jma_weather_info"

# --- B: 天気予報 ---
FORECAST_URL = "https://www.jma.go.jp/bosai/forecast/data/forecast/{office}.json"
OVERVIEW_URL = "https://www.jma.go.jp/bosai/forecast/data/overview_forecast/{office}.json"
FORECAST_AREA_URL = "https://www.jma.go.jp/bosai/forecast/const/forecast_area.json"
WEEK_AREA_URL = "https://www.jma.go.jp/bosai/forecast/const/week_area.json"
FORECAST_SCAN_INTERVAL = 600  # 秒（予報。オプションの scan_interval とは別）
# weather の今日の欄: この時（日本時間）からは、予報ではなくアメダスの今日の実測を出す
TODAY_MIN_OBSERVED_FROM_HOUR = 9   # 最低はふつう朝のうちに出る
TODAY_MAX_OBSERVED_FROM_HOUR = 15  # 最高はふつう昼過ぎに出る
EVENT_FORECAST = "jma_weather_forecast"
# 地域の表では別の office だが、予報・概況の JSON は親の office の中にあるもの（2026-12-09 確認）
FORECAST_OFFICE_ALIAS = {"014030": "014100", "460040": "460100"}

# --- C: アメダス ---
AMEDAS_TABLE_URL = "https://www.jma.go.jp/bosai/amedas/const/amedastable.json"
AMEDAS_LATEST_URL = "https://www.jma.go.jp/bosai/amedas/data/latest_time.txt"
AMEDAS_POINT_URL = "https://www.jma.go.jp/bosai/amedas/data/point/{code}/{block}.json"
AMEDAS_SCAN_INTERVAL = 300  # 秒（観測は 10 分ごと）
EVENT_AMEDAS = "jma_weather_amedas"
CONF_AMEDAS_STATION = "amedas_station"
AMEDAS_AUTO = "auto"

# ナウキャスト（D、0.6.0）
NOWCAST_TIMES_URL = "https://www.jma.go.jp/bosai/jmatile/data/nowc/targetTimes_{}.json"
NOWCAST_TILE_URL = (
    "https://www.jma.go.jp/bosai/jmatile/data/nowc/{base}/none/{valid}/surf/{element}/{z}/{x}/{y}.png"
)
NOWCAST_TIMES_TTL = 60  # 秒（地点の間で時刻の一覧を使い回す）
NOWCAST_SCAN_INTERVAL = 300  # 秒（雨は 5 分、雷・竜巻は 10 分ごと）
EVENT_NOWCAST = "jma_weather_nowcast"
CONF_NOWCAST_CUSTOM = "nowcast_custom_location"
CONF_NOWCAST_LOCATION = "nowcast_location"
CONF_NOWCAST_THRESHOLD = "nowcast_rain_threshold"
HEAVY_RAIN_MM_H = 20.0
NOWCAST_GATE_MINUTES = 15
NOWCAST_MAX_AGE_MINUTES = 30

# --- Phase E: kikikuru (risk maps) and designated river flood forecasts ---
KIKIKURU_TIMES_URL = "https://www.jma.go.jp/bosai/jmatile/data/risk/targetTimes.json"
KIKIKURU_DATA_URL = "https://www.jma.go.jp/bosai/jmatile/data/risk/{base}/{member}/{valid}/surf/{element}/"
KIKIKURU_SCAN_INTERVAL = 600
KIKIKURU_TIMES_TTL = 60  # 秒（地点の間で時刻の一覧を使い回す）
EVENT_KIKIKURU = "jma_weather_kikikuru"
CONF_KIKIKURU_RADIUS = "kikikuru_radius_km"
DEFAULT_KIKIKURU_RADIUS = 2.0
KIKIKURU_MAX_AGE_MINUTES = 30
KIKIKURU_ZOOM = 10

# --- Phase F: text weather information ---
TEXT_INDEX_URL = "https://www.jma.go.jp/bosai/information/data/r8/information.json"
TEXT_BODY_URL = "https://www.data.jma.go.jp/developer/xml/data/{name}.xml"
TEXT_SCAN_INTERVAL = 300
TEXT_INDEX_TTL = 60.0
EVENT_TEXT = "jma_weather_text"
TEXT_LATEST_HOURS = 24
TEXT_BODY_MAX_TRIES = 6  # 本文が取れない行をあきらめるまでの回数

# --- G: 台風 ---
TYPHOON_FEED_URLS = (
    FEED_EXTRA_LONG_URL,
    "https://www.data.jma.go.jp/developer/xml/feed/other_l.xml",
)
TYPHOON_PRODUCT_RE = re.compile(r"^VPTW6\d$")  # VPTW60〜VPTW69（62 の先も受ける）
PRODUCT_TYPHOON_PROB = "VPTA50"
TYPHOON_SCAN_INTERVAL = 600
TYPHOON_FEED_TTL = FEED_TTL
TYPHOON_MAX_AGE_H = 12
TYPHOON_PROB_MAX_AGE_H = 12  # 確率の報は本文の発表時刻がこれより古ければ捨てる
EVENT_TYPHOON = "jma_weather_typhoon"

# --- G: 火山 ---
VOLCANO_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/eqvol_l.xml"
VOLCANO_WARNING_URL = "https://www.jma.go.jp/bosai/volcano/data/warning.json"
VOLCANO_LIST_URL = "https://www.jma.go.jp/bosai/volcano/const/volcano_list.json"
VOLCANO_PRODUCTS = ("VFVO50", "VFVO53", "VFVO54", "VFVO55", "VFVO56", "VFVO70")
VOLCANO_SCAN_INTERVAL = 600
VOLCANO_TTL = FEED_TTL
VOLCANO_NEAR_KM = 60.0
VOLCANO_REPORT_RE = re.compile(r"_VFVO(50|53|54|55|56|70)_")  # file names the volcano coordinator owns in bad_reports
TYPHOON_REPORT_RE = re.compile(r"_(VPTW6\d|VPTA50)_")  # file names the typhoon coordinator owns in bad_reports
FETCH_WARN_AFTER = 3  # consecutive fetch failures of one report before the single warning
VOLCANO_RECENT_H = 24  # forecasts, warnings and flashes older than this in the feed are not fetched
EVENT_VOLCANO = "jma_weather_volcano"

# 指定河川洪水予報（VXKO。H）
KOZUI_FEED_URL = FEED_EXTRA_URL
KOZUI_FEED_LONG_URL = FEED_EXTRA_LONG_URL
KOZUI_SHORT_SPAN_H = 6  # an empty short feed is not a gap until the last success is older than this
KOZUI_SCAN_INTERVAL = 120
KOZUI_TTL = FEED_TTL
KOZUI_MAX_AGE_H = 48
KOZUI_PARALLEL = 6  # bodies fetched at once (prefecture mode reads every bulletin in the window)
EVENT_KOZUI = "jma_weather_kozui"
CONF_KOZUI_RIVERS = "kozui_rivers"
CONF_VOLCANOES = "volcanoes"


# 地点ごとに選ぶ項目（警報・注意報と防災情報は常に見る）
CONF_FEATURES = "features"
FEATURES: tuple[str, ...] = ("forecast", "amedas", "nowcast", "kikikuru", "kozui", "text", "typhoon", "volcano")


def enabled_features(options) -> set[str]:
    """オプションの見る項目。キーが無ければ全部（0.10 以前の地点）。知らないキーは捨てる。"""
    chosen = options.get(CONF_FEATURES)
    if chosen is None:
        return set(FEATURES)
    return {f for f in chosen if f in FEATURES}
