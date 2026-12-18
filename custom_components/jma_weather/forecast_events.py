"""予報の日ごとの変化（イベント jma_weather_forecast の changes）。"""
from __future__ import annotations

import datetime as dt

FIELDS = ("condition", "pop_max", "temp_max", "temp_min")


def diff_days(prev_days: list[dict], curr_days: list[dict], today: dt.date) -> list[dict]:
    """前回と今回の両方にある日について、変わった項目の前後を返す。

    今日の降水確率（枠が減るだけで変わる）と、出どころ（週間の日の値 / 6 時間の枠）が替わった日の降水確率は比べない。
    """
    prev = {d["date"]: d for d in prev_days}
    today_s = today.isoformat()
    out: list[dict] = []
    for cur in sorted(curr_days, key=lambda d: d["date"]):
        old = prev.get(cur["date"])
        if old is None:
            continue
        for f in FIELDS:
            if f == "pop_max" and (
                cur["date"] == today_s
                or (old.get("source") == "week" and cur.get("source") == "short")
                or old.get("pop_source") != cur.get("pop_source")
            ):
                continue
            before, after = old.get(f), cur.get(f)
            if f in ("temp_max", "temp_min") and after is None:
                continue  # no longer forecast (e.g. today's morning minimum after 5:00), not a change
            if before != after:
                out.append({"date": cur["date"], "field": f, "before": before, "after": after})
    return out
