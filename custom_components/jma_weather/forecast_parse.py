"""気象庁の予報 JSON（短期・週間）と天気概況の解析（HA 非依存の純関数）。"""
from __future__ import annotations

import datetime as dt
import copy
from typing import Any

_SLOT = dt.timedelta(hours=6)

# 週間予報（文が無い）で condition を決めるための、天気コードのおおよその文。
# 気象庁のサイトの表は見つからなかったので、主なコードだけを置く。無いコードは百の位で決める。
_TELOP: dict[str, str] = {
    "100": "晴", "101": "晴時々曇", "102": "晴一時雨", "103": "晴時々雨", "104": "晴一時雪",
    "105": "晴時々雪", "106": "晴一時雨か雪", "107": "晴時々雨か雪", "108": "晴一時雨か雷雨",
    "110": "晴後時々曇", "111": "晴後曇", "112": "晴後一時雨", "113": "晴後時々雨", "114": "晴後雨",
    "115": "晴後一時雪", "116": "晴後時々雪", "117": "晴後雪", "118": "晴後雨か雪", "119": "晴後雨か雷雨",
    "120": "晴朝夕一時雨", "121": "晴朝の内一時雨", "122": "晴夕方一時雨", "123": "晴山沿い雷雨",
    "124": "晴山沿い雪", "125": "晴午後は雷雨", "126": "晴昼頃から雨", "127": "晴夕方から雨",
    "128": "晴夜は雨", "130": "朝の内霧後晴", "131": "晴明け方霧", "132": "晴朝夕曇",
    "140": "晴時々雨で雷を伴う", "160": "晴一時雪か雨", "170": "晴時々雪か雨", "181": "晴後雪か雨",
    "200": "曇", "201": "曇時々晴", "202": "曇一時雨", "203": "曇時々雨", "204": "曇一時雪",
    "205": "曇時々雪", "206": "曇一時雨か雪", "207": "曇時々雨か雪", "208": "曇一時雨か雷雨",
    "209": "霧", "210": "曇後時々晴", "211": "曇後晴", "212": "曇後一時雨", "213": "曇後時々雨",
    "214": "曇後雨", "215": "曇後一時雪", "216": "曇後時々雪", "217": "曇後雪", "218": "曇後雨か雪",
    "219": "曇後雨か雷雨", "220": "曇朝夕一時雨", "221": "曇朝の内一時雨", "222": "曇夕方一時雨",
    "223": "曇日中時々晴", "224": "曇昼頃から雨", "225": "曇夕方から雨", "226": "曇夜は雨",
    "228": "曇昼頃から雪", "229": "曇夕方から雪", "230": "曇夜は雪", "231": "曇海上海岸は霧か霧雨",
    "240": "曇時々雨で雷を伴う", "250": "曇時々雪で雷を伴う", "260": "曇一時雪か雨",
    "270": "曇時々雪か雨", "281": "曇後雪か雨",
    "300": "雨", "301": "雨時々晴", "302": "雨時々止む", "303": "雨時々雪", "304": "雨か雪",
    "306": "大雨", "308": "雨で暴風を伴う", "309": "雨一時雪", "311": "雨後晴", "313": "雨後曇",
    "314": "雨後時々雪", "315": "雨後雪", "316": "雨か雪後晴", "317": "雨か雪後曇",
    "320": "朝の内雨後晴", "321": "朝の内雨後曇", "322": "雨朝晩一時雪", "323": "雨昼頃から晴",
    "324": "雨夕方から晴", "325": "雨夜は晴", "326": "雨夕方から雪", "327": "雨夜は雪",
    "328": "雨一時強く降る", "329": "雨一時みぞれ", "340": "雪か雨", "350": "雨で雷を伴う",
    "361": "雪か雨後晴", "371": "雪か雨後曇",
    "400": "雪", "401": "雪時々晴", "402": "雪時々止む", "403": "雪時々雨", "405": "大雪",
    "406": "風雪強い", "407": "暴風雪", "409": "雪一時雨", "411": "雪後晴", "413": "雪後曇",
    "414": "雪後雨", "420": "朝の内雪後晴", "421": "朝の内雪後曇", "422": "雪昼頃から雨",
    "423": "雪夕方から雨", "425": "雪一時強く降る", "426": "雪後みぞれ", "427": "雪一時みぞれ",
    "450": "雪で雷を伴う",
}


def resolve_areas(forecast_area: dict, week_area: dict, office: str, class10: str) -> dict:
    """地点の office・class10 から、予報の地域・気温の地点・週間の地域を決める。"""
    items = forecast_area.get(office)
    if not items:
        raise ValueError(f"office {office} not in forecast_area")
    item = next((x for x in items if x.get("class10") == class10), None)
    if item is None or not item.get("amedas"):
        raise ValueError(f"class10 {class10} not in forecast_area[{office}]")
    weeks = week_area.get(office) or []
    # 同じ srf が複数あることがあり、報に無い地域が先に来ることもある。
    # srf が一致するものを先に、残りを後ろに並べた候補から、解析のときに報にあるものを選ぶ。
    ordered = [w for w in weeks if w.get("srf") == class10] + [
        w for w in weeks if w.get("srf") != class10
    ]
    candidates = [{"week": w["week"], "amedas": w["amedas"]} for w in ordered]
    first = candidates[0] if candidates else {"week": "", "amedas": ""}
    return {
        "class10": class10,
        "amedas": item["amedas"][0],
        "week_code": first["week"],
        "week_amedas": first["amedas"],
        "week_candidates": candidates,
    }


def _num(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v: Any) -> int | None:
    f = _num(v)
    return None if f is None else int(f)


def _str(v: Any) -> str | None:
    return None if v in (None, "") else str(v)


def _date(iso: str) -> str:
    return iso[:10]


def _area(ts: dict, code: str) -> dict | None:
    return next((a for a in ts.get("areas", []) if a.get("area", {}).get("code") == code), None)


def _at(lst: list | None, i: int) -> Any:
    return lst[i] if lst is not None and i < len(lst) else None


def _empty_day(date: str, source: str) -> dict:
    return {
        "date": date, "source": source, "weather_code": None, "weather_text": None,
        "condition": None, "pop_max": None, "temp_max": None, "temp_min": None,
        "wind": None, "wave": None, "reliability": None, "pop_source": None,
    }


def weather_condition(code: str, text: str) -> str:
    """気象庁の天気コードと文を HA の condition に当てる（日ごとの予報なので夜の区別はしない）。"""
    t = (text or _TELOP.get(code or "", "")).replace("　", " ")
    head = (code or "0")[:1]
    rain = "雨" in t or "みぞれ" in t
    snow = "雪" in t
    # HA has no "snow with thunder". Snow without rain stays snow; the thunder is in the text
    if snow and not rain and head != "3":
        return "snowy"
    if "雷" in t:
        return "lightning-rainy"
    if "大雨" in t or "激しく" in t or "暴風雨" in t:
        return "pouring"
    if "みぞれ" in t or (rain and snow):
        return "snowy-rainy"
    if head == "4":
        return "snowy"
    if head == "3" or rain:
        return "rainy"
    if "霧" in t:
        return "fog"
    if head == "1":
        return "partlycloudy" if ("くもり" in t or "曇" in t) else "sunny"
    if head == "2":
        return "partlycloudy" if "晴" in t else "cloudy"
    return "cloudy"


def parse_forecast(raw: list, areas: dict) -> dict:
    """予報 JSON（[0] 短期・[1] 週間）を日ごとの表と 6 時間ごとの降水確率にする。"""
    short = raw[0]
    days: dict[str, dict] = {}
    report_date = _date(short.get("reportDatetime", "")) if short.get("reportDatetime") else None

    # 短期: 天気・風・波
    ts0 = short["timeSeries"][0]
    a0 = _area(ts0, areas["class10"]) or {}
    for i, t in enumerate(ts0.get("timeDefines", [])):
        d = days.setdefault(_date(t), _empty_day(_date(t), "short"))
        code = _str(_at(a0.get("weatherCodes"), i))
        text = _str(_at(a0.get("weathers"), i))
        d["weather_code"] = code
        d["weather_text"] = text
        d["condition"] = weather_condition(code, text or "") if code else None
        d["wind"] = _str(_at(a0.get("winds"), i))
        d["wave"] = _str(_at(a0.get("waves"), i))

    # 短期: 6 時間ごとの降水確率
    pop_slots: list[dict] = []
    if len(short["timeSeries"]) > 1:
        ts1 = short["timeSeries"][1]
        a1 = _area(ts1, areas["class10"]) or {}
        for i, t in enumerate(ts1.get("timeDefines", [])):
            p = _int(_at(a1.get("pops"), i))
            if p is not None:
                pop_slots.append({"start": t, "pop": p})
    for s in pop_slots:
        d = days.get(_date(s["start"]))
        if d is not None:
            d["pop_max"] = s["pop"] if d["pop_max"] is None else max(d["pop_max"], s["pop"])
            d["pop_source"] = "slots"

    # 短期: 気温（00:00 = 朝の最低、09:00 = 日中の最高）
    if len(short["timeSeries"]) > 2:
        ts2 = short["timeSeries"][2]
        a2 = _area(ts2, areas["amedas"]) or {}
        for i, t in enumerate(ts2.get("timeDefines", [])):
            v = _num(_at(a2.get("temps"), i))
            d = days.get(_date(t))
            if d is None or v is None:
                continue
            if t[11:16] == "00:00":
                d["temp_min"] = v
            elif t[11:16] == "09:00":
                d["temp_max"] = v
        # 5 時・11 時の報の今日の 00:00 は、朝の最低ではない（朝の最低はもう予報しない）。日中の最高と
        # 同じ値のことが多いが、最高より高い値が入る地点もある（2026-12-27 の 5 時の報で確認）。値によらず捨てる
        today = days.get(report_date)
        if today is not None and today["temp_min"] is not None:
            today["temp_min"] = None
            today["_no_min"] = True

    # 週間: 短期にある日は欠けだけ補う
    if len(raw) > 1:
        week = raw[1]["timeSeries"]
        cands = areas.get("week_candidates") or (
            [{"week": areas["week_code"], "amedas": areas["week_amedas"]}]
            if areas.get("week_code") else []
        )
        w0 = w1 = None
        for c in cands:
            w0 = _area(week[0], c["week"])
            if w0 is not None:
                w1 = _area(week[1], c["amedas"]) if len(week) > 1 else None
                break
        if w0 is not None:
            for i, t in enumerate(week[0].get("timeDefines", [])):
                date = _date(t)
                code = _str(_at(w0.get("weatherCodes"), i))
                vals = {
                    "weather_code": code,
                    "condition": weather_condition(code, "") if code else None,
                    "weather_text": _TELOP.get(code or "") or None,
                    "pop_max": _int(_at(w0.get("pops"), i)),
                    "reliability": _str(_at(w0.get("reliabilities"), i)),
                    "temp_max": _num(_at((w1 or {}).get("tempsMax"), i)),
                    "temp_min": _num(_at((w1 or {}).get("tempsMin"), i)),
                }
                d = days.setdefault(date, _empty_day(date, "week"))
                for k, v in vals.items():
                    if k == "temp_min" and d.get("_no_min"):
                        continue  # the short report has no minimum for today; the week's is not newer
                    if d[k] is None:
                        d[k] = v
                        if k == "pop_max" and v is not None:
                            d["pop_source"] = "week"

    for d in days.values():
        d.pop("_no_min", None)
    return {
        "report_datetime": short.get("reportDatetime", ""),
        "days": [days[k] for k in sorted(days)],
        "pop_slots": pop_slots,
    }


def parse_overview(raw: dict) -> dict:
    """天気概況 JSON。"""
    return {
        "report_datetime": raw.get("reportDatetime", ""),
        "headline": raw.get("headlineText", "") or "",
        "text": raw.get("text", "") or "",
    }


def blend_today(
    fc_max: float | None, fc_min: float | None,
    obs_max: float | None, obs_min: float | None, now: dt.datetime,
) -> dict[str, tuple[float | None, str | None]]:
    """weather の今日の欄の最高・最低を、予報とアメダスの今日の実測から決める。

    返す値は {"temp_max": (値, 出どころ), "temp_min": (値, 出どころ)}。出どころは "forecast" / "observed" / None。
    最低は 9 時から、最高は 15 時から実測をそのまま使う。それより前は、最低は低い方・最高は高い方を使う
    （実測がまだ予報に届いていなければ予報）。片方しか無ければそれを使う。
    """
    from .const import TODAY_MAX_OBSERVED_FROM_HOUR, TODAY_MIN_OBSERVED_FROM_HOUR

    def pick(fc, obs, from_hour, better):
        if obs is None:
            return (fc, "forecast" if fc is not None else None)
        if fc is None or now.hour >= from_hour or better(obs, fc) == obs:
            return (obs, "observed")
        return (fc, "forecast")

    return {
        "temp_max": pick(fc_max, obs_max, TODAY_MAX_OBSERVED_FROM_HOUR, max),
        "temp_min": pick(fc_min, obs_min, TODAY_MIN_OBSERVED_FROM_HOUR, min),
    }


def day_for(days: list, today: dt.date, offset: int) -> dict | None:
    """today から offset 日後の日の予報（表に無ければ None）。"""
    target = (today + dt.timedelta(days=offset)).isoformat()
    return next((d for d in days if d["date"] == target), None)


def pop_now(pop_slots: list, now: dt.datetime) -> int | None:
    """now を含む 6 時間の枠の降水確率。"""
    for s in pop_slots:
        start = dt.datetime.fromisoformat(s["start"])
        if start <= now < start + _SLOT:
            return s["pop"]
    return None


def carry_over(prev: dict | None, cur: dict, today: dt.date) -> dict:
    """新しい報 cur に、直前の報 prev の今の枠と今日の最高気温を引き継いだ写しを返す。

    17 時の報などは、最初の降水確率の枠が始まるまで今の枠が無く、今日の最高気温も落ちる。
    引き継ぐのは pop_slots の先頭 1 枠（pop_max は変えない）と、今日の temp_max だけ。
    """
    out = copy.deepcopy(cur)
    if prev is None:
        return out
    slots = out["pop_slots"]
    if slots:
        first = dt.datetime.fromisoformat(slots[0]["start"])
        for s in reversed(prev.get("pop_slots", [])):
            start = dt.datetime.fromisoformat(s["start"])
            if start < first <= start + _SLOT:
                slots.insert(0, dict(s))
                break
    key = today.isoformat()
    day = next((d for d in out["days"] if d["date"] == key), None)
    if day is not None and day["temp_max"] is None:
        old = next((d for d in prev.get("days", []) if d["date"] == key), None)
        if old is not None and old["temp_max"] is not None:
            day["temp_max"] = old["temp_max"]
    return out
