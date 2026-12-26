# ha-jma-weather

**English** | [日本語](README.ja.md)

[![Tests](https://github.com/yhi264/ha-jma-weather/actions/workflows/tests.yml/badge.svg)](https://github.com/yhi264/ha-jma-weather/actions/workflows/tests.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A [Home Assistant](https://www.home-assistant.io/) custom integration that exposes **weather warnings, advisories, and emergency warnings** issued by the **Japan Meteorological Agency (JMA / 気象庁)** for any municipality in Japan.

It polls the official JMA disaster-prevention XML (R06 集約通報, VPWS50) and creates, per location, an aggregate sensor (number of active warnings) plus one `binary_sensor` per phenomenon (thunderstorm, heavy rain, flood, …).

> **Status: 0.13.0 (warnings/advisories + disaster-prevention info + weather forecast + AMeDAS observations + nowcast + kikikuru risk maps + text weather information + typhoon & volcano + designated-river flood forecasts + events).** See the roadmap below.

## Features

- 🗾 Pick any municipality in Japan from a UI dropdown — no manual codes
- ⚡ One `binary_sensor` per phenomenon (`on` while issued/continuing) — easy automations
- 📊 Aggregate sensor with the full active-warning list in attributes
- 🚨 Emergency Warning (特別警報) detection
- 📍 Multiple locations (add the integration once per location)
- 🔁 Robust against JMA's "no warning" placeholder quirk; auto-recovers from fetch failures
- 🌐 Minimal dependencies — Home Assistant's built-in HTTP client and Pillow + `defusedxml` (safe XML parsing)
- 🖼️ Own icon (0.11.3; in `custom_components/jma_weather/brand/`, shown by Home Assistant versions that read brand images from custom integrations)

## Installation

Requires Home Assistant 2024.12 or later (tests run on 2026.12.2).

### HACS (custom repository)

1. HACS → Integrations → ⋮ (top-right) → **Custom repositories**
2. Add `https://github.com/yhi264/ha-jma-weather` with category **Integration**
3. Install **JMA Weather**, then restart Home Assistant

> Once this repository is published to the HACS default store, the custom-repository step will no longer be necessary.

### Manual

Copy `custom_components/jma_weather/` into your Home Assistant `config/custom_components/` directory and restart.

## Configuration

Settings → Devices & Services → **Add Integration** → **JMA Weather**. The setup wizard fetches `area.json` and walks you through:

1. **Forecast region** (prefecture / 府県予報区) — dropdown
2. **Municipality** (市町村) — dropdown
3. **Coordinates** — defaults to your Home Assistant home location (kept for compatibility; the nowcast location is set in the options, see below)
4. **What to watch** (0.11.0) — tick the items for this location: weather forecast, AMeDAS, nowcast, kikikuru, designated river flood forecasts, text weather information, typhoon, volcano. All are ticked by default. Warnings, advisories and disaster-prevention info (including the `kozui` binary sensor) are always watched.

An unticked item is neither fetched nor created, and its entities are removed from the entity registry. Ticking it again in the options re-creates them with the same entity IDs (names or areas you changed by hand are not restored). Locations set up before 0.11.0 watch everything. Without the weather forecast there is no `weather` entity; without AMeDAS the `weather` entity shows the forecast only.

Options (changeable later): **update interval** in seconds (default `300` = 5 min, minimum `60`). Note: the warning data source is a single nationwide document shared by one coordinator across all locations, so the warning poll interval is taken from the first-configured location; the per-location disaster-info poll honors each location's interval.

## Entities (one device per location)

### Aggregate sensor

- **`sensor.jma_weather_<class20>_warnings`** — number of active warnings/advisories (int)
  - Attributes: `summary` (e.g. `雷注意報・大雨警報` / `なし`), `warnings` (list of `{code, name, level, status}` — `level` is the warning's 警戒レベル or null), `max_level` (highest active 警戒レベル, or null if none), `has_special_warning`, `report_datetime`, `area_name`
  - Example: `sensor.jma_weather_1310100_warnings`

### Per-phenomenon binary sensors

- **`binary_sensor.jma_weather_<class20>_<group>`** — `on` while that phenomenon is **issued (発表) or continuing (継続)** (`device_class: safety`)
  - Attributes: `level` (the warning's 警戒レベル, or null), `status`. A single phenomenon spans advisory→warning→emergency levels; `level` reflects the highest active one.
  - Example: `binary_sensor.jma_weather_1310100_kaminari`

#### Phenomena (all enabled by default — disable any you don't need in the entity settings)

| group | Phenomenon | JMA codes |
|---|---|---|
| `kaminari` | Thunderstorm / 雷 | 14 |
| `ooame` | Heavy rain / 大雨 | 10 / 03 / 43 / 33 |
| `kozui` | Flood / 洪水 | 18 / 04 |
| `boufuu` | Gale / 暴風 | 05 / 35 |
| `boufuusetsu` | Snowstorm / 暴風雪 | 02 / 32 |
| `ooyuki` | Heavy snow / 大雪 | 12 / 06 / 36 |
| `nami` | High waves / 波浪 | 16 / 07 / 37 |
| `takashio` | Storm surge / 高潮 | 19 / 08 / 48 / 38 |
| `kyoufuu` | Strong wind / 強風 | 15 |
| `noumu` | Dense fog / 濃霧 | 20 |
| `dosha` | Landslide / 土砂災害 | 29 / 09 / 49 / 39, and any other code whose name contains 土砂災害 |
| `tokubetsu` | Emergency Warning (any) / 特別警報 | 32 / 33 / 35 / 36 / 37 / 38 / 39, and any other code whose name contains 特別警報 |
| `fuusetsu` | Snow & wind / 風雪 | 13 |
| `kansou` | Dry air / 乾燥 | 21 |
| `nadare` | Avalanche / なだれ | 22 |
| `teion` | Low temperature / 低温 | 23 |
| `shimo` | Frost / 霜 | 24 |
| `chakuhyou` | Icing / 着氷 | 25 |
| `chakusetsu` | Snow accretion / 着雪 | 26 |
| `yuusetsu` | Snowmelt / 融雪 | 17 |

> **Note:** In the R06 format, flood (洪水) warnings are not in the warning feed. Since 0.10.0 the `kozui` sensor is driven by the designated-river flood forecasts (VXKO); see "Designated-river flood forecasts" below.

#### Disaster-prevention info (Phase 2b, enabled by default)

| entity_id suffix | Information |
|---|---|
| `tatsumaki` | Tornado advisory (竜巻注意情報, including the eyewitness version) — (0.11.2) on only when the advisory lists your municipality (falls back to the whole prefecture if the report has no municipality list), ~1h validity. A later advisory for another part of the prefecture does not switch it off before your advisory expires |
| `kirokuame` | Record short-time heavy rain (記録的短時間大雨情報) — prefecture-level |

Attributes: `info_type`, `report_datetime`, `headline`, plus `valid_until` and `target_areas` (primary subdivisions such as 大隅地方) for the tornado advisory.

**Behaviour changes in 0.13.0:**

- Forecast: snow with thunder and no rain is now `snowy`, not `lightning-rainy` (HA has no condition for snow with thunder; the thunder stays in `weather_text` and in the thunderstorm advisory).
- Forecast: today's minimum in the 5:00 and 11:00 reports is now always dropped. On a day that cools down it can be higher than today's maximum; 0.12.0 dropped it only when the two were equal.

**0.12.0:** the `doshakei` binary sensor (土砂災害警戒情報, VXWW50) was removed — use the `dosha` warning sensor above, which covers the landslide warnings in the R06 warning feed. Existing `doshakei` entities are removed from the entity registry on the first start of 0.12.0.

**Behaviour changes in 0.12.0:**

- All `jma_weather_*` events now fire after the entity states have been updated, so an automation reading a state sees the new value.
- Nowcast: after a round in which an element was stale, missing or failed, the first good round only sets the state (no `*_approaching` event). Thunder and tornado failures are counted per element.
- Forecast: right after each report, `pop_now` uses the previous report's current slot; from the 17:00 report until midnight `temp_max_today` keeps the earlier report's value (no false `temp_max` change event); "today" rolls over at JST 0/6/12/18 without waiting for the next fetch. Right after a restart there is no previous report to carry over, so the new report is used as it is. In the 5:00 and 11:00 reports JMA no longer forecasts today's morning minimum and repeats today's maximum in its place; that value is now dropped, so today's low (`templow`) is empty until midnight and no `temp_min` change event is fired for it. In the `weather` entity, today's high and low now also use today's AMeDAS observations (when AMeDAS is chosen for the location): the low is the lower of forecast and observed until 9:00 and the observed low from 9:00; the high is the higher of the two until 15:00 and the observed high from 15:00 (JST). The attributes `today_temp_max_source` / `today_temp_min_source` say which was used (`forecast` / `observed`). The `fc_*` sensors stay forecast-only. As a result, `pop_slots` (in the `jma_weather_forecast` event) and the `slots` attribute may include one slot carried over from the previous report (additive).
- `jma_weather_info` for `kirokuame` has a `source` key (see below); new-format reports are classified by their information tag (情報タグ).
- Text information: at startup only the bodies that are displayed are fetched; a body that keeps failing logs one warning and is given up after 6 tries; a cancelled (取消) linear rainband report turns `senjo` off.
- Typhoon: VPTW6x products are accepted; same-time corrections are chosen reliably; the `warning_area` event's `eta` can be the analysis time (you are already inside the area); stale probability reports are dropped; an unparsable report is logged once and not fetched again. Each typhoon entry in the coordinator data (`typhoons`) also has an `updated` key (the feed entry time; additive).
- Volcano: surrounding-sea warnings are excluded per municipality; ashfall amounts are compared correctly across the old and new code tables.
- Designated-river flood: when rivers alone turn `binary_sensor.…_kozui` on, its `level` / `status` show the highest river (`status` is the river's kind, e.g. 「レベル２氾濫注意報」); an older bulletin fetched late no longer fires after a newer one; a cancellation without a prefecture list is still handled.
- Logs no longer contain map-tile coordinates, AMeDAS station URLs or the municipality code (coordinator names use a short entry id).
- JMA feeds are fetched once and shared between locations.

## Events (0.3.0)

The integration fires Home Assistant events you can use as automation triggers. No events are fired on the first fetch after Home Assistant starts, the integration reloads, or a location is added (so a restart never re-notifies), nor on a failed fetch.

### `jma_weather_warning` — a warning/advisory changed

Fired once per location × phenomenon when something changes (not on an unchanged "continuing" re-issue).

| key | meaning |
|---|---|
| `class20_code` / `area_name` | municipality code / name |
| `group` / `phenomenon` | phenomenon (group from the table above / Japanese name) |
| `change` | `issued` / `upgraded` (advisory→warning, higher alert level, …) / `downgraded` / `changed` (different report of equal strength) / `cleared` |
| `before` / `after` | `{code, name, kind, level}` (`kind` is 注意報 / 警報 / 特別警報; a code missing from the table is classified by its name — 特別警報 → 特別警報, 警報 → 警報, anything else → 注意報, since 0.7.0), or null |
| `report_datetime` | issue time |

### `jma_weather_info` — a new disaster-prevention report

Fired once for each new tornado advisory or record short-time heavy rain report. Tornado advisories that do not list your municipality are not fired. Keys: `kind` (`tatsumaki` / `kirokuame`; `doshakei` until 0.11.x), `class20_code`, `area_name`, `active`, `info_type`, `headline`, `report_datetime`, plus the same extras as the sensor attributes above. For `kirokuame`, `source` is `VPFJ50` (old format) or `VPBS50` (new 気象防災速報 format); the same rainfall reported in both formats within 10 minutes fires once.

Record short-time heavy rain reports (and tornado advisories that have no municipality list) are issued per prefecture, so every location in the same prefecture receives the same report once. Filter with `class20_code`, or drop duplicates with `report_datetime`.

```yaml
automation:
  - alias: Heavy rain escalated to a warning or higher
    triggers:
      - trigger: event
        event_type: jma_weather_warning
        event_data:
          class20_code: "1310100"
          group: ooame
          change: upgraded
    actions:
      - action: notify.mobile_app
        data:
          message: "{{ trigger.event.data.area_name }}: {{ trigger.event.data.after.name }}"
```

## Weather forecast (0.4.0)

One `weather` entity and a set of forecast sensors per location, from the JMA short-range (3 days) and weekly (7 days) forecasts and the forecast overview text. Fetched every 10 minutes (JMA publishes at 05, 11 and 17 JST). "Today" always means the current date in Japan time, not the first entry of the report.

| Entity | Default | Notes |
|---|---|---|
| `weather.jma_weather_<class20>` | on | Daily forecast up to 7 days; attributes `weather_text`, `wind`, `wave`, `overview_headline`, `overview_text`, `report_datetime` |
| `sensor.…_fc_weather_today` / `_weather_tomorrow` | on | Forecast text; attributes `weather_code`, `condition` |
| `sensor.…_fc_pop_today_max` / `_pop_tomorrow_max` / `_pop_now` | on | Precipitation probability (%). `pop_now` = the current 6-hour slot; attribute `slots` |
| `sensor.…_fc_temp_max_today` / `_temp_max_tomorrow` / `_temp_min_tomorrow` | on | °C |
| `sensor.…_fc_weather_day2`, `_wind_today/_tomorrow`, `_wave_today/_tomorrow`, `_overview`, `_report_datetime` | off | |
| `sensor.…_fc_week_d{3..6}_weather/_pop/_temp_max/_temp_min/_reliability` | off | 3–6 days ahead |

Missing values (e.g. no wave forecast inland) are `unknown`.

### `jma_weather_forecast` — a new forecast or overview

Fired once per new report (not on the first fetch after startup, not on failures, not for an older snapshot). Common keys: `kind` (`forecast` / `overview`), `class10_code`, `class20_code`, `area_name`, `report_datetime`.

- `forecast`: `days` (date, `weather_code`, `weather_text`, `condition`, `pop_max`, `temp_max`, `temp_min`, `reliability`, …), `pop_slots`, and `changes` — a list of `{date, field, before, after}` for fields (`condition`, `pop_max`, `temp_max`, `temp_min`) that changed since the previous report. Today's `pop_max` and days that switched from the weekly to the short-range forecast are not compared for `pop_max`.
- `overview`: `headline`, `text`.

```yaml
automation:
  - alias: Tomorrow's forecast turned rainy
    triggers:
      - trigger: event
        event_type: jma_weather_forecast
        event_data:
          class20_code: "1310100"
          kind: forecast
    conditions:
      - "{{ trigger.event.data.changes | selectattr('date', 'eq', (now() + timedelta(days=1)).date() | string) | selectattr('field', 'eq', 'condition') | selectattr('after', 'in', ['rainy', 'pouring', 'lightning-rainy', 'snowy-rainy']) | list | count > 0 }}"
    actions:
      - action: notify.mobile_app
        data:
          message: "{{ trigger.event.data.area_name }}: tomorrow's forecast changed to rain"
```

## AMeDAS observations (0.5.0)

Latest 10-minute observations from one JMA AMeDAS station per location, fetched every 5 minutes.

**Choosing the station.** In the integration's options, pick the station from the stations in the same prefecture (sorted by reading, with the elements each one observes). `Auto` (default) uses the station of the temperature forecast for the location's forecast area. In Hokkaido, Okinawa and a few other areas, the list covers a sub-region rather than the whole prefecture.

**Filling gaps.** Many stations observe only some elements (e.g. rain only, or no pressure). A missing element is taken from the nearest station that has it, within 20 km (60 km for pressure and visibility); otherwise it is `unknown`. Every sensor shows where its value came from in the attributes `station_code`, `station_name`, `observed_at`, and `distance_km` when filled from another station.

| Entity (`sensor.jma_weather_<class20>_am_…`) | Default | Unit / notes |
|---|---|---|
| `temp`, `humidity` | on | °C, % |
| `precip_10m`, `precip_1h` | on | mm |
| `precip_3h`, `precip_24h` | off | mm |
| `wind_speed` | on | m/s (10-minute mean) |
| `wind_direction` | off | 16-point compass text; attribute `degrees` |
| `gust` | off | Today's peak gust, m/s; attributes `direction`, `time` |
| `temp_max_today`, `temp_min_today` | on | °C; attribute `time` (reset at midnight JST; `unknown` for the 00:00 observation, which belongs to the previous day) |
| `sun_10m`, `sun_1h` | off | min, h |
| `pressure` | off | Sea-level pressure, hPa; attribute `station_pressure` |
| `visibility` | off | m |
| `snow_depth` | off | cm (hourly; snow stations only) |
| `weather` | off | (0.13.0) Observed weather as Japanese text (`雪` snow, `みぞれ` sleet, `雨` rain, …). Hourly, and only at stations that observe it (weather observatories); not filled from other stations, so `unknown` elsewhere. Attribute `code` |
| `observed_at` | off | Timestamp of the selected station's latest observation |
| `binary_sensor.jma_weather_<class20>_am_rain` | on | `on` while there was precipitation in the last 10 minutes or the last hour |

The `weather` entity also gets the current temperature, humidity, wind and pressure from AMeDAS (omitted when the observation is older than one hour).

### `jma_weather_amedas` — rain started / stopped

- `rain_start`: not raining → 10-minute precipitation > 0.
- `rain_stop`: raining → 1-hour precipitation is 0 (no rain for an hour). Using the 1-hour value avoids flapping in light rain (0.5 mm resolution).

Keys: `kind`, `class20_code`, `area_name`, `observed_at`, `station_code`, `station_name`, `precipitation10m`, `precipitation1h`. Not fired on the first fetch after startup, right after a failure, or when the precipitation source station changes.

Thresholds (heat, strong wind, heavy rain) are left to automations:

```yaml
automation:
  - alias: Hot outside
    triggers:
      - trigger: numeric_state
        entity_id: sensor.jma_weather_1310100_am_temp
        above: 35
    actions:
      - action: notify.mobile_app
        data:
          message: "It is above 35 °C."
```

## Nowcast (0.6.0)

JMA's high-resolution precipitation nowcast, thunder nowcast and tornado nowcast at one point per location: now and up to one hour ahead (rain every 5 minutes, thunder and tornado every 10 minutes). The values are read from JMA's map tiles, so each value is the **lower bound of a class** (e.g. `5` means 5–10 mm/h), not an exact amount.

**Location.** By default the nowcast is read at the location's AMeDAS station. To use another point (your home, for instance), turn on **Choose the nowcast location myself** in the integration's options and pick the point on the map. The coordinates stay in Home Assistant and are not shown in entity attributes.

**Rain threshold.** In the options, choose whether rain starts at **1 mm/h or more** (default) or **includes light rain** (under 1 mm/h).

| Entity (`sensor.jma_weather_<class20>_nc_…`) | Default | Notes |
|---|---|---|
| `rain_now` | on | mm/h, lower bound of the class (`0.1` = under 1, `0` = none); attribute `range` |
| `rain_max_1h` | on | Highest class now or within the hour; attributes `range`, `at` |
| `rain_start_in` | on | Minutes until rain at or above the threshold (`0` = raining now; `unknown` = none within the hour) |
| `thunder_now`, `thunder_max_1h` | on | Thunder activity 0–4; `at` on the max |
| `tornado_now` | off | Tornado probability 0–2 |
| `tornado_max_1h` | on | Tornado probability 0–2 within the hour; attribute `at` |
| `binary_sensor.jma_weather_<class20>_nc_rain_1h` | on | `on` when rain at or above the threshold is falling now or expected within the hour; attribute `start_in` |

All have attributes `basetime` (JST) and `location_source` (`option` or `amedas:<station>`). Where the radar has no data, or the data is more than 30 minutes old, the values are `unknown` rather than 0.

### `jma_weather_nowcast` — something is coming within the hour

| `kind` | When | Extra keys |
|---|---|---|
| `rain_approaching` | Not raining now, and rain at or above the threshold is newly expected | `minutes`, `max_mm_h`, `max_range` |
| `heavy_rain_approaching` | 20 mm/h or more now or within the hour | `minutes` (`0` = now), `max_mm_h`, `max_range` |
| `thunder_approaching` | Thunder activity 2 or more now or within the hour | `level`, `minutes` |
| `tornado_approaching` | Tornado probability 1 or more now or within the hour | `level`, `minutes` |

Keys: `kind`, `class20_code`, `area_name`, `basetime`, plus the extra keys. Each kind fires once and is not repeated until the condition has been gone for 15 minutes, so a flickering forecast does not spam you. Not fired on the first fetch after startup, right after a failure, or when the data is missing or stale.

```yaml
automation:
  - alias: Rain is coming
    triggers:
      - trigger: event
        event_type: jma_weather_nowcast
        event_data:
          class20_code: "1310100"
          kind: rain_approaching
    actions:
      - action: notify.mobile_app
        data:
          message: "Rain in about {{ trigger.event.data.minutes }} minutes."
```

## Kikikuru risk maps (0.7.0)

JMA's キキクル (risk distribution) for landslides, inundation and river floods, and JMA's designated-river flood forecasts, at the nowcast point of each location (updated every 10 minutes).

- **Landslide (`land`) and inundation (`inund`)** are read at the nowcast point (1 km mesh).
- **River flood (`flood`) and designated river flood forecasts (`river`)** take the highest level among river sections within a radius of the point (default 2 km; change it in the options under **Kikikuru river search radius**).

| Entity | Values |
|---|---|
| `sensor.jma_weather_<class20>_ks_land` | 0 none, 1 caution (注意), 2 warning (警戒), 3 danger (危険), 4 disaster imminent (災害切迫) |
| `sensor.jma_weather_<class20>_ks_inund` | same |
| `sensor.jma_weather_<class20>_ks_flood` | same, for the nearby rivers |
| `sensor.jma_weather_<class20>_ks_river` | 0 none, 1 seen on calm days, meaning not confirmed (0.10.1: label `段階1`, no `alert_level`), 2 氾濫注意, 3 氾濫警戒, 4 氾濫危険, 5 氾濫発生 |
| `binary_sensor.jma_weather_<class20>_ks_alert` | `on` when any of the above is at warning level 3 equivalent or higher (`land`/`inund`/`flood` ≥ 2, `river` ≥ 3); attribute `elements` |

Attributes: `label` (Japanese name), `alert_level` (警戒レベル equivalent), `basetime`, `location_source`; `radius_km` on `flood` and `river`; `areas` (forecast section names) on `river`. When an element cannot be read or the data is more than 30 minutes old it is `unknown`, and `ks_alert` is `unknown` rather than `off` unless another element is already at warning level.

### `jma_weather_kikikuru` — a level changed

Fired for each element whose level changed, up or down. Keys: `class20_code`, `area_name`, `element` (`land` / `inund` / `flood` / `river`), `level`, `previous`, `direction` (`up` / `down`), `label`, `alert_level`, `basetime`; `areas` for `river`. Not fired on the first fetch after startup, or when the level was unknown just before.

```yaml
automation:
  - alias: Landslide risk is high
    triggers:
      - trigger: event
        event_type: jma_weather_kikikuru
        event_data:
          class20_code: "1310100"
          element: land
          direction: up
    conditions:
      - "{{ trigger.event.data.level >= 3 }}"
    actions:
      - action: notify.mobile_app
        data:
          message: "Landslide risk: {{ trigger.event.data.label }}"
```

> The colours and levels follow JMA's legend and map configuration. As of release they have not yet been seen with real risk on the map (no heavy rain in December).


## Text weather information (0.8.0)

The weather offices' text reports: the prefecture's and the region's 気象解説情報 (weather commentary, issued ahead of heavy rain, storms and the like), the prefecture's 気象防災速報 (e.g. a linear rainband expected within three hours) and tide reports.

| Entity | Notes |
|---|---|
| `sensor.jma_weather_<class20>_info_pref` | Title of the latest prefecture commentary; `なし` when none was issued in the last 24 hours |
| `sensor.jma_weather_<class20>_info_region` | Same for the region (e.g. 九州北部地方) |
| `binary_sensor.jma_weather_<class20>_senjo` | `on` while a linear rainband (線状降水帯) report covers the location's forecast area and is still valid (three hours) |

Sensor attributes: `headline`, `tags` (e.g. `大雨`, `落雷`), `areas`, `report_datetime`, `info_type`, `serial`, `event_id`, `summary` (概況), `advice` (防災事項), `notes` (補足事項), `last_issue` (true when the report says it is the last one). The binary sensor has `headline`, `report_datetime`, `kind`, `until`.

### `jma_weather_text` — a new report

Fired once for each new report. Keys: `class20_code`, `area_name`, `kind` (`pref` / `region` / `sokuho` / `tide`), `title`, `headline`, `tags`, `areas`, `info_type`, `serial`, `event_id`, `report_datetime`; `sokuho` also has `targets_location` (whether the location's forecast area is covered). Not fired for the reports already listed at startup, or right after a failed fetch.

A regional report is fired for **every** location in that region, so filter by `class20_code` to be notified once:

```yaml
automation:
  - alias: Heavy rain commentary
    triggers:
      - trigger: event
        event_type: jma_weather_text
        event_data:
          class20_code: "1310100"
    conditions:
      - "{{ '大雨' in trigger.event.data.tags }}"
    actions:
      - action: notify.mobile_app
        data:
          message: "{{ trigger.event.data.title }}: {{ trigger.event.data.headline }}"
```

Record short-time heavy rain (`kirokuame`) is now also read from the new 気象防災速報 format, in addition to the old 府県気象情報.

## Typhoon and volcano (0.9.0)

Per location: the probability of entering a typhoon's storm area, the nearest typhoon, whether you are inside a storm area, the volcanic alert level, and ashfall.

| Entity | Notes |
|---|---|
| `sensor.jma_weather_<class20>_typhoon_prob_24h` | Probability (%) that your area enters a typhoon's storm area within 24 h. Maximum over typhoons; 0 when there is none |
| `sensor.jma_weather_<class20>_typhoon_prob_5d` | The same within 5 days |
| `sensor.jma_weather_<class20>_typhoon_distance` | Distance (km) to the nearest typhoon centre; unknown when there is none |
| `binary_sensor.jma_weather_<class20>_typhoon_storm` | `on` while you are inside a typhoon's storm area |
| `sensor.jma_weather_<class20>_volcano_level` | Highest volcanic alert level among volcanoes whose warning targets your municipality or that lie within 60 km; 0 when none |
| `sensor.jma_weather_<class20>_volcano_watched` (0.10.1) | Names of the volcanoes being watched (`なし` when none). Attributes: `mode` (`auto` / `selected`), `volcanoes` (`name`, `code`, `relation`, `distance_km`) |
| `binary_sensor.jma_weather_<class20>_ashfall` | `on` while an ashfall forecast of "moderate" or more (0.1 mm or more in the new format), or a volcanic ash warning/advisory, covers your municipality |

**Choosing volcanoes (0.10.1):** the option "Volcanoes to watch" replaces the 60 km rule with the volcanoes you choose (at any distance; `relation` is `selected`). Volcanoes whose warning targets your municipality are always watched. Eruption-flash events follow the same choice.

### `jma_weather_typhoon`

Keys: `class20_code`, `area_name`, `kind`, `event_id`, `number`, `name`, `report_datetime`, `distance_km`. `kind` is `formed`, `warning_area` (the forecast storm-warning area newly covers you; `eta` is the first forecast time), `storm_entered` or `storm_left`.

```yaml
automation:
  - alias: Inside a typhoon's storm area
    triggers:
      - trigger: event
        event_type: jma_weather_typhoon
        event_data:
          class20_code: "1310100"
          kind: storm_entered
    actions:
      - action: notify.mobile_app
        data:
          message: "Typhoon No. {{ trigger.event.data.number }}: you are now inside the storm area."
```

### `jma_weather_volcano`

Keys: `class20_code`, `area_name`, `kind`, `volcano`, `volcano_code`, `info_type`, `report_datetime`, `headline`. `kind` is `warning` (`level`, `last_level`, `condition`), `eruption` (eruption flash for your municipality or a volcano within 60 km) or `ashfall` (`amount`).

> **Note:** The typhoon messages were built from JMA's published samples; which feed carries them has not yet been confirmed with a live typhoon. Volcanic ash warnings/advisories are a new product whose names are provisional.

## Designated-river flood forecasts (0.10.0)

Flood forecast bulletins for rivers designated by the national or prefectural government (Level 2 flood advisory to Level 5 flood emergency warning) are received per location (every 2 minutes).

- **Which rivers:** when the option "Designated river flood forecasts: rivers to watch" is empty, every bulletin whose forecast offices include this location's prefecture is used. When rivers are chosen, only those rivers are used, regardless of prefecture.
- One river's bulletin can name several prefectures (for example, the upper and middle Chikugo River names Fukuoka, Saga and Oita). In prefecture mode distant rivers in the same prefecture are included too; choose rivers to watch only the nearby ones.

| Entity | Value |
|---|---|
| `sensor.jma_weather_<class20>_kozui_level` | Highest level among the watched rivers: 0 none, 2 caution, 3 warning, 4 danger, 5 flooding. `unknown` when unavailable |
| `sensor.jma_weather_<class20>_kozui_watched` (0.10.1) | Names of the chosen rivers, or `<prefecture>の指定河川すべて` in prefecture mode. Attributes: `mode`, `rivers`, `codes`, `prefecture` |
| `binary_sensor.jma_weather_<class20>_kozui` (existing) | `on` while any watched river is at Level 2 or above (also `on` for old-format flood warnings/advisories) |

Attributes: `kozui_level` has `rivers` (per active river: `code`, `name`, `level`, `kind`, `condition`, `headline`, `report_datetime`), `mode` (`prefecture` / `selected`) and `watched`. The `kozui` binary sensor also has `rivers`, and its `level` / `status` follow the warnings; when rivers alone turn it on they show the highest river (`status` is the river's kind, e.g. 「レベル２氾濫注意報」).
A river with no bulletin in the last 48 hours is no longer listed as active. While fetching fails, `kozui_level` is `unknown` but the `kozui` binary sensor keeps the last known rivers.

The kikikuru `ks_river` sensor (0.7.0) reads the risk map near the nowcast point; this one reads the bulletins.
The options dialog shows the rivers and volcanoes currently watched (0.10.1). JMA publishes no table of which designated rivers belong to which prefecture, so prefecture mode cannot list the rivers by name before a bulletin arrives.

### `jma_weather_kozui` — a new bulletin

Fired for every bulletin about a watched river (new, continued, lifted, corrected, cancelled). Keys: `class20_code`, `area_name`, `river_code`, `river_name`, `level`, `previous`, `direction` (`up` / `down` / `same`), `kind`, `kind_code`, `condition`, `info_type`, `headline`, `report_datetime`, `mode`.
Not fired on the first fetch after start-up or on the first fetch after a failure (bulletins from that time still reach the sensor; also trigger on `kozui_level` state changes if you must not miss one). A cancellation has `level` 0.

```yaml
automation:
  - alias: A nearby river is at Level 3 or higher
    triggers:
      - trigger: event
        event_type: jma_weather_kozui
        event_data:
          class20_code: "1310100"
          direction: up
    conditions:
      - "{{ trigger.event.data.level >= 3 }}"
    actions:
      - action: notify.mobile_app
        data:
          message: "{{ trigger.event.data.river_name }}: {{ trigger.event.data.headline }}"
```

> **Note:** The public bulletins carry only the headline; water levels, rainfall and the districts expected to flood are not included. Corrected and cancelled bulletins have not been seen in real data yet.

## Multiple locations

Add the integration once per location (1 config entry = 1 location). Locations in the same prefecture register as independent entries; entities and devices never collide (keyed by municipality code).

## Automation example

```yaml
automation:
  - alias: Notify on thunderstorm advisory
    triggers:
      - trigger: state
        entity_id: binary_sensor.jma_weather_1310100_kaminari
        to: "on"
    actions:
      - action: notify.mobile_app
        data:
          message: "A thunderstorm advisory has been issued for your area."
```

## Data source & disclaimer

Data: Japan Meteorological Agency disaster-prevention information (`https://www.jma.go.jp/bosai/`). This project is not affiliated with or endorsed by the JMA.

## Roadmap

- The main JMA products are now covered.

## Development

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements-test.txt
./.venv/bin/pytest tests/ -q
```

## License

MIT License © 2026 yhi264
