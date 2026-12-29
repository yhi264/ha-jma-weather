# ha-jma-weather

[English](README.md) | **日本語**

[![Tests](https://github.com/yhi264/ha-jma-weather/actions/workflows/tests.yml/badge.svg)](https://github.com/yhi264/ha-jma-weather/actions/workflows/tests.yml)
[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://hacs.xyz/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

気象庁（JMA）の防災情報から、日本国内の任意の市町村の**気象警報・注意報・特別警報**を取得する [Home Assistant](https://www.home-assistant.io/) カスタムインテグレーションです。

公式の防災情報XML（R06 集約通報 VPWS50）をポーリングし、地点ごとに「発表中の件数」を表す集約センサーと、現象ごと（雷・大雨・洪水…）の `binary_sensor` を提供します。

> **ステータス：0.13.2（警報・注意報＋防災気象情報＋天気予報＋アメダス＋ナウキャスト＋キキクル＋文章の気象情報＋台風・火山＋指定河川洪水予報＋イベント）。** ロードマップは下記。

## 特長

- 🗾 日本国内の市町村を UI のドロップダウンから選択（コード手入力不要）
- ⚡ 現象ごとに `binary_sensor`（発表中＝`on`）→ オートメーションが書きやすい
- 📊 集約センサーの属性に発表中警報の全リスト
- 🚨 特別警報の検出
- 📍 複数地点対応（地点ごとに統合を追加）
- 🔁 JMA の「警報なし」プレースホルダ仕様に頑健、取得失敗からは自動復帰
- 🌐 依存は最小限（HA 同梱の HTTP クライアントと Pillow＋安全な XML パース用 `defusedxml`）
- 🖼️ 独自のアイコン（0.11.3。`custom_components/jma_weather/brand/` に同梱。カスタム統合の brand 画像を読む版の Home Assistant で表示される）

## インストール

Home Assistant 2024.12 以降が必要です（試験は 2026.12.2 で行っています）。

### HACS

1. HACS を開き、**JMA Weather (気象庁)** を検索（`yhi264/ha-jma-weather`。似た名前の統合があります）
2. ダウンロード → Home Assistant を再起動

> 検索に出ないときは、⋮（右上）→ **カスタムリポジトリ** で `https://github.com/yhi264/ha-jma-weather` を種別 **Integration** で追加してください。

### 手動

`custom_components/jma_weather/` を HA の `config/custom_components/` に配置して再起動。

## 設定（UI）

設定 → デバイスとサービス → **統合を追加** → **JMA Weather**。`area.json` を取得し、ウィザードで以下を選択します:

1. **府県予報区**（都道府県）をドロップダウンから選択
2. **市町村**を選択
3. **座標**を確認（既定は HA のホーム座標。互換のために残しているもので、ナウキャストの地点は下のオプションで選びます）

オプション（後から変更可）：**更新間隔（秒）**（既定 `300`＝5分、最小 `60`）。注: 警報データ源は全国共通の1電文を全地点で1つのコーディネーターが共有するため、警報の取得間隔は最初に登録した地点の値が使われます（防災情報は地点ごとの間隔を尊重）。

## エンティティ（地点ごとに 1 デバイス）

### 集約センサー

- **`sensor.jma_weather_<class20>_warnings`** — 発表中の警報・注意報の**件数**（int）
  - 属性: `summary`（例「雷注意報・大雨警報」/「なし」）、`warnings`（`{code, name, level, status}` のリスト — `level` は各警報・注意報の警戒レベル、なければ null）、`max_level`（発表中の最大警戒レベル、なければ null）、`has_special_warning`、`report_datetime`、`area_name`
  - 例: `sensor.jma_weather_1310100_warnings`

### 現象ごと binary_sensor

- **`binary_sensor.jma_weather_<class20>_<group>`** — その現象が**発表中または継続中**なら `on`（`device_class: safety`）
  - 属性: `level`（警報・注意報の警戒レベル、なければ null）、`status`（発表／継続／なし）。1 現象が注意報〜特別警報の複数レベルを束ね、`level` に最上位を表示
  - 例: `binary_sensor.jma_weather_1310100_kaminari`

#### 現象一覧（すべて既定で有効・不要なものは HA のエンティティ設定で個別 OFF）

| group | 現象 | JMA コード |
|---|---|---|
| `kaminari` | 雷 | 14 |
| `ooame` | 大雨 | 10 / 03 / 43 / 33 |
| `kozui` | 洪水 | 18 / 04 |
| `boufuu` | 暴風 | 05 / 35 |
| `boufuusetsu` | 暴風雪 | 02 / 32 |
| `ooyuki` | 大雪 | 12 / 06 / 36 |
| `nami` | 波浪 | 16 / 07 / 37 |
| `takashio` | 高潮 | 19 / 08 / 48 / 38 |
| `kyoufuu` | 強風 | 15 |
| `noumu` | 濃霧 | 20 |
| `dosha` | 土砂災害 | 29 / 09 / 49 / 39（表に無いコードでも名前に「土砂災害」を含むもの） |
| `tokubetsu` | 特別警報（いずれか）集約 | 32 / 33 / 35 / 36 / 37 / 38 / 39（表に無いコードでも名前に「特別警報」を含むもの） |
| `fuusetsu` | 風雪 | 13 |
| `kansou` | 乾燥 | 21 |
| `nadare` | なだれ | 22 |
| `teion` | 低温 | 23 |
| `shimo` | 霜 | 24 |
| `chakuhyou` | 着氷 | 25 |
| `chakusetsu` | 着雪 | 26 |
| `yuusetsu` | 融雪 | 17 |

> **注:** R06 形式では洪水警報・注意報は警報のフィードに含まれません。`kozui` は 0.10.0 から指定河川洪水予報（VXKO）で動きます（下の「指定河川洪水予報」）。

#### 防災気象情報（Phase 2b・既定で有効）

| entity_id suffix | 情報 |
|---|---|
| `tatsumaki` | 竜巻注意情報（目撃情報付きを含む。約1時間有効）。（0.11.2）報の対象の市町村に地点が含まれるときだけ on（市町村の一覧が無い報は府県単位）。同じ府県の別の地域だけの報が後から出ても、地点の報の期限までは on のまま |
| `kirokuame` | 記録的短時間大雨情報（府県単位） |

属性: `info_type` / `report_datetime` / `headline`、竜巻は `valid_until` と `target_areas`（大隅地方などの一次細分区域）。

**0.13.0 での挙動の変化:**

- 天気予報: 雪に雷を伴い、雨を含まない予報は、`lightning-rainy` ではなく `snowy` にします（HA に「雷を伴う雪」の状態はありません。雷は `weather_text` と雷注意報で分かります）。
- 天気予報: 5 時・11 時の報の今日の最低気温の欄は、値によらず捨てます。冷え込む日は今日の最高より高い値が入ることがあり、0.12.0 は最高と同じ値のときしか捨てていませんでした。

**0.12.0:** 土砂災害警戒情報（VXWW50）の `doshakei` の二値センサーをなくしました。上の警報の `dosha` を使ってください（R06 の警報のフィードの土砂災害の警報を見ます）。今ある `doshakei` のエンティティは、0.12.0 の最初の起動で登録から消えます。

**0.12.0 での挙動の変化:**

- `jma_weather_*` のイベントはすべて、エンティティの状態を更新した後に流します（自動化が状態を読むと新しい値になっています）。
- ナウキャスト: ある要素が古い・無い・失敗だった回の後、最初の正常な回は状態を入れるだけで `*_approaching` のイベントは流しません。雷・竜巻の失敗は要素ごとに数えます。
- 天気予報: 報の直後は、`pop_now` は直前の報の現在の枠を使います。17 時の報から 0 時までは、`temp_max_today` は前の報の値を保ち（`temp_max` の変化のイベントも誤って出しません）、「今日」は次の取得を待たずに日本時間の 0・6・12・18 時に切り替わります。再起動の直後は引き継ぐ直前の報が無いので、新しい報をそのまま使います。5 時・11 時の報では、気象庁は今朝の最低気温をもう予報せず、その欄に今日の最高気温と同じ値を入れてきます。0.12.0 ではこの値を捨てるので、今日の最低（`templow`）は 0 時まで空になり、`temp_min` の変化のイベントも出しません。`weather` の今日の最高・最低は、その地点でアメダスを選んでいれば、今日の実測も使います。最低は 9 時まで予報と実測の低い方、9 時からは実測。最高は 15 時まで予報と実測の高い方、15 時からは実測です（日本時間）。属性 `today_temp_max_source`・`today_temp_min_source` に、どちらを使ったか（`forecast`・`observed`）を出します。`fc_*` のセンサーは予報のままです。このため `pop_slots`（`jma_weather_forecast` のイベント）と属性 `slots` に、直前の報から引き継いだ枠が 1 つ入ることがあります（項目が増えるだけです）。
- `kirokuame` の `jma_weather_info` に `source` が付きます（下を参照）。新形式の報は情報タグで種類を決めます。
- 文章の情報: 起動時は表示している本文だけを取ります。取れ続けない本文は警告を 1 回ログに出し、6 回で諦めます。取消の線状降水帯の報で `senjo` を off にします。
- 台風: VPTW6x を受けます。同じ時刻の訂正を確実に選びます。`warning_area` の `eta` が解析時刻のことがあります（すでに域の中）。古い確率の報は捨てます。解析できない報はログを 1 回だけ出し、取り直しません。コーディネーターの data の台風の各項（`typhoons`）に `updated`（フィードの項の時刻）が付きます（項目が増えるだけです）。
- 火山: 周辺海域の警報を市町村ごとに除きます。降灰の量は新旧のコード表をまたいで正しく比べます。
- 指定河川洪水予報: 川だけで `binary_sensor.…_kozui` が on になるとき、`level`・`status` は最も高い川を示します（`status` は川の種類。例「レベル２氾濫注意報」）。遅れて取れた古い電文は、新しい電文の後に流しません。府県の一覧の無い取消の電文も扱います。
- ログに、地図タイルの座標・アメダスの観測所の URL・市町村コードを出しません（コーディネーターの名前は短いエントリー ID）。
- 気象庁のフィードは 1 回だけ取り、地点どうしで共有します。

## イベント（0.3.0）

自動化のトリガーに使える HA のイベントを流します。HA の起動直後・統合の読み込み直し・地点を足した最初の取得では流しません（再起動のたびに通知が鳴らないように）。取得に失敗した回も流しません。

### `jma_weather_warning` — 警報・注意報の変化

地点 × 現象ごとに、変化があったときだけ 1 回流します（中身の変わらない「継続」では流しません）。

| キー | 内容 |
|---|---|
| `class20_code` / `area_name` | 市町村コード・市町村名 |
| `group` / `phenomenon` | 現象（上の表の group・日本語名） |
| `change` | `issued`（発表）/ `upgraded`（格上げ。注意報→警報、警戒レベルの上昇など）/ `downgraded`（格下げ）/ `changed`（同じ強さの別の報）/ `cleared`（解除） |
| `before` / `after` | `{code, name, kind, level}`（`kind` は 注意報・警報・特別警報。表に無いコードは名前で決めます: 特別警報 → 特別警報、警報 → 警報、ほかは注意報。0.7.0 から）。無いときは null |
| `report_datetime` | 発表時刻 |

### `jma_weather_info` — 防災情報の新しい報

竜巻注意情報・記録的短時間大雨情報が新しく出るたびに 1 回流します。地点の市町村を含まない竜巻注意情報では流しません。キーは `kind`（`tatsumaki` / `kirokuame`。0.11.x までは `doshakei` も）、`class20_code`、`area_name`、`active`、`info_type`、`headline`、`report_datetime` と、上の防災情報センサーの属性と同じもの。`kirokuame` には `source`（`VPFJ50` は旧形式、`VPBS50` は新形式の気象防災速報）が付きます。同じ雨が両方の形式で 10 分以内に出ても 1 回だけ流します。

記録的短時間大雨情報（と、市町村の一覧の無い竜巻注意情報）は府県単位なので、同じ府県の地点ごとに同じ報が 1 回ずつ流れます。`class20_code` で絞るか、`report_datetime` で重複を除いてください。

```yaml
automation:
  - alias: 東京都千代田区の大雨が警報以上に上がったら通知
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

## 天気予報（0.4.0）

地点ごとに `weather` エンティティ 1 つと予報のセンサーを出します。出どころは気象庁の短期予報（3 日）・週間予報（7 日）・天気概況です。10 分ごとに取得します（発表は 5・11・17 時）。「今日」は報の並びではなく、日本時間の現在の日付です。

| エンティティ | 既定 | 説明 |
|---|---|---|
| `weather.jma_weather_<class20>` | 有効 | 日ごとの予報（最大 7 日）。属性 `weather_text`・`wind`・`wave`・`overview_headline`・`overview_text`・`report_datetime` |
| `sensor.…_fc_weather_today` / `_weather_tomorrow` | 有効 | 天気の文。属性 `weather_code`・`condition` |
| `sensor.…_fc_pop_today_max` / `_pop_tomorrow_max` / `_pop_now` | 有効 | 降水確率（%）。`pop_now` はいまの 6 時間の枠、属性 `slots` |
| `sensor.…_fc_temp_max_today` / `_temp_max_tomorrow` / `_temp_min_tomorrow` | 有効 | ℃ |
| `sensor.…_fc_weather_day2`・`_wind_today/_tomorrow`・`_wave_today/_tomorrow`・`_overview`・`_report_datetime` | 無効 | |
| `sensor.…_fc_week_d{3..6}_weather/_pop/_temp_max/_temp_min/_reliability` | 無効 | 3〜6 日後 |

値が無いもの（内陸の波など）は `unknown` です。

### `jma_weather_forecast` — 新しい予報・天気概況

新しい報ごとに 1 回流します（起動直後の最初の取得・取得失敗・古い写しでは流しません）。共通のキー: `kind`（`forecast` / `overview`）・`class10_code`・`class20_code`・`area_name`・`report_datetime`。

- `forecast`: `days`（日付・`weather_code`・`weather_text`・`condition`・`pop_max`・`temp_max`・`temp_min`・`reliability` など）・`pop_slots`・`changes`。`changes` は前回の報から変わった項目（`condition`・`pop_max`・`temp_max`・`temp_min`）の `{date, field, before, after}` の一覧です。今日の降水確率と、週間から短期に替わった日の降水確率は比べません。
- `overview`: `headline`・`text`。

```yaml
automation:
  - alias: 明日の予報が雨に変わった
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
          message: "{{ trigger.event.data.area_name }}：明日の予報が雨に変わりました"
```

## アメダス（0.5.0）

地点ごとに 1 つのアメダス観測所の、10 分ごとの最新の観測を出します。5 分ごとに取得します。

**観測所の選び方。** 統合のオプションで、同じ県の観測所（読みの順。観測している項目を添えて表示）から選びます。既定の「自動」は、その地点の予報の気温に使われる観測所です。北海道・沖縄などでは、一覧は県全体ではなく地域ごとです。

**無い項目の補い。** 雨だけの観測所や気圧の無い観測所が多くあります。選んだ観測所に無い項目は、その項目を持つ最寄りの観測所（20 km 以内。気圧と視程は 60 km 以内）の値で補い、無ければ `unknown` にします。どの観測所の値かは、各センサーの属性 `station_code`・`station_name`・`observed_at`（補ったときは `distance_km` も）に出ます。

| エンティティ（`sensor.jma_weather_<class20>_am_…`） | 既定 | 単位・備考 |
|---|---|---|
| `temp`・`humidity` | 有効 | ℃・% |
| `precip_10m`・`precip_1h` | 有効 | mm |
| `precip_3h`・`precip_24h` | 無効 | mm |
| `wind_speed` | 有効 | m/s（10 分間の平均） |
| `wind_direction` | 無効 | 16 方位の文字。属性 `degrees` |
| `gust` | 無効 | 今日の最大瞬間風速 m/s。属性 `direction`・`time` |
| `temp_max_today`・`temp_min_today` | 有効 | ℃。属性 `time`（日本時間 0 時に切り替わる。0:00 の観測は前日の分なので `unknown`） |
| `sun_10m`・`sun_1h` | 無効 | 分・時間 |
| `pressure` | 無効 | 海面気圧 hPa。属性 `station_pressure`（現地気圧） |
| `visibility` | 無効 | m |
| `snow_depth` | 無効 | cm（正時のみ。積雪を観測する所だけ） |
| `weather` | 無効 | (0.13.0) 観測した天気の文字（`雪`・`みぞれ`・`雨` など）。正時のみ。天気を観測する気象台などを選んだときだけで、ほかの観測所では補わず `unknown`。属性 `code` |
| `observed_at` | 無効 | 選んだ観測所の最新の観測時刻 |
| `binary_sensor.jma_weather_<class20>_am_rain` | 有効 | 直近 10 分か 1 時間に降水があれば `on` |

`weather` エンティティにも、アメダスのいまの気温・湿度・風・気圧が入ります（観測が 1 時間より古いときは出しません）。

### `jma_weather_amedas` — 雨の降り出し・やみ

- `rain_start`: 降っていない状態から、10 分間の降水量が 0 より大きくなったとき。
- `rain_stop`: 降っている状態から、1 時間の降水量が 0 になったとき（1 時間降らなかった）。弱い雨（0.5 mm 刻み）で、やみ・降り出しを繰り返さないためです。

キー: `kind`・`class20_code`・`area_name`・`observed_at`・`station_code`・`station_name`・`precipitation10m`・`precipitation1h`。起動直後の最初の取得、取得失敗の直後、降水の出どころの観測所が替わった回には流しません。

暑さ・強風・大雨などのしきい値は、自動化で書きます。

```yaml
automation:
  - alias: 35℃ を超えた
    triggers:
      - trigger: numeric_state
        entity_id: sensor.jma_weather_1310100_am_temp
        above: 35
    actions:
      - action: notify.mobile_app
        data:
          message: "気温が 35℃ を超えました"
```

## ナウキャスト（0.6.0）

気象庁の高解像度降水ナウキャスト・雷ナウキャスト・竜巻発生確度ナウキャストを、地点ごとに 1 点で、いまと 1 時間先まで出します（雨は 5 分ごと、雷・竜巻は 10 分ごと）。気象庁の地図のタイルの色から読むので、値は**段階の下限**です（例: `5` は 5〜10 mm/h）。ちょうどの量ではありません。

**地点。** 既定では、その地点のアメダス観測所の位置で見ます。自宅など別の点で見たいときは、統合のオプションで「ナウキャストの座標を自分で選ぶ」をオンにして、地図で点を選びます。座標は HA の中だけに残り、エンティティの属性には出しません。

**降り出しのしきい値。** オプションで「1 mm/h 以上」（既定）か「弱い雨（1 mm/h 未満）も含める」を選びます。

| エンティティ（`sensor.jma_weather_<class20>_nc_…`） | 既定 | 備考 |
|---|---|---|
| `rain_now` | 有効 | mm/h、段階の下限（`0.1` は 1 未満、`0` は雨なし）。属性 `range` |
| `rain_max_1h` | 有効 | いまと 1 時間以内の最大の段階。属性 `range`・`at` |
| `rain_start_in` | 有効 | しきい値以上の雨までの分（`0` はいま降っている。1 時間以内に無ければ `unknown`） |
| `thunder_now`・`thunder_max_1h` | 有効 | 雷の活動度 0〜4。最大には `at` |
| `tornado_now` | 無効 | 竜巻の発生確度 0〜2 |
| `tornado_max_1h` | 有効 | 1 時間以内の竜巻の発生確度 0〜2。属性 `at` |
| `binary_sensor.jma_weather_<class20>_nc_rain_1h` | 有効 | いま、または 1 時間以内にしきい値以上の雨があれば `on`。属性 `start_in` |

どれにも属性 `basetime`（日本時間）・`location_source`（`option` か `amedas:<観測所>`）があります。レーダーの欠けや、データが 30 分より古いときは、0 ではなく `unknown` にします。

### `jma_weather_nowcast` — 1 時間以内に来る

| `kind` | いつ | 追加のキー |
|---|---|---|
| `rain_approaching` | いま降っていなくて、しきい値以上の雨が新しく予測された | `minutes`・`max_mm_h`・`max_range` |
| `heavy_rain_approaching` | いまか 1 時間以内に 20 mm/h 以上 | `minutes`（`0` はいま）・`max_mm_h`・`max_range` |
| `thunder_approaching` | いまか 1 時間以内に雷の活動度 2 以上 | `level`・`minutes` |
| `tornado_approaching` | いまか 1 時間以内に竜巻の発生確度 1 以上 | `level`・`minutes` |

キー: `kind`・`class20_code`・`area_name`・`basetime` と追加のキー。種類ごとに 1 回流し、条件が 15 分続けて消えるまでは同じ種類を流しません（予測の揺れで何度も通知しないため）。起動直後の最初の取得、取得失敗の直後、データの欠け・古いときは流しません。

```yaml
automation:
  - alias: 雨が来る
    triggers:
      - trigger: event
        event_type: jma_weather_nowcast
        event_data:
          class20_code: "1310100"
          kind: rain_approaching
    actions:
      - action: notify.mobile_app
        data:
          message: "あと {{ trigger.event.data.minutes }} 分ほどで雨が降りそうです"
```

## キキクル（0.7.0）

気象庁のキキクル（土砂災害・浸水害・洪水害の危険度分布）と指定河川洪水予報を、地点ごとにナウキャストの点で出します（10 分ごと）。

- **土砂（`land`）と浸水（`inund`）** は、ナウキャストの点の 1 km 四方の値です。
- **洪水（`flood`）と指定河川洪水予報（`river`）** は、点から半径の中にかかる川の区間のうち、いちばん高い値です（既定 2 km。オプションの「キキクルで川を探す半径」で変えられます）。

| エンティティ | 値 |
|---|---|
| `sensor.jma_weather_<class20>_ks_land` | 0 なし、1 注意、2 警戒、3 危険、4 災害切迫 |
| `sensor.jma_weather_<class20>_ks_inund` | 同上 |
| `sensor.jma_weather_<class20>_ks_flood` | 同上（近くの川） |
| `sensor.jma_weather_<class20>_ks_river` | 0 なし、2 氾濫注意、3 氾濫警戒、4 氾濫危険、5 氾濫発生 |
| `binary_sensor.jma_weather_<class20>_ks_alert` | どれかが警戒レベル 3 相当以上（`land`・`inund`・`flood` は 2 以上、`river` は 3 以上）で `on`。属性 `elements` |

属性: `label`（日本語の名前）、`alert_level`（警戒レベル相当）、`basetime`、`location_source`。`flood`・`river` に `radius_km`、`river` に `areas`（予報区間の名前）。読めない要素や、30 分より古いデータは `unknown` です。そのとき `ks_alert` は、ほかの要素がすでに警戒以上でなければ `off` ではなく `unknown` になります。

### `jma_weather_kikikuru` — 段階が変わった

要素ごとに、段階が上がったときも下がったときも流します。キー: `class20_code`・`area_name`・`element`（`land` / `inund` / `flood` / `river`）・`level`・`previous`・`direction`（`up` / `down`）・`label`・`alert_level`・`basetime`。`river` は `areas` も。起動直後の最初の取得と、直前が不明だったときは流しません。

```yaml
automation:
  - alias: 土砂災害の危険度が高い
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
          message: "土砂キキクル: {{ trigger.event.data.label }}"
```

> 色と段階は気象庁の凡例と地図の設定に合わせています。公開の時点では、実際に危険度が出ている地図ではまだ確かめていません（12 月で大雨が無いため）。


## 文章の気象情報（0.8.0）

気象台が文章で出す情報です。県と地方の気象解説情報（大雨や荒天の前などに出る解説）、県の気象防災速報（線状降水帯の直前予測など）、潮位の情報を扱います。

| エンティティ | 備考 |
|---|---|
| `sensor.jma_weather_<class20>_info_pref` | 県の最新の気象解説情報の表題。24 時間以内に出ていなければ `なし` |
| `sensor.jma_weather_<class20>_info_region` | 地方（九州北部地方など）の同じもの |
| `binary_sensor.jma_weather_<class20>_senjo` | 線状降水帯の報が地点の一次細分区域に出ていて、有効（3 時間）な間 `on` |

センサーの属性: `headline`・`tags`（`大雨`・`落雷` など）・`areas`・`report_datetime`・`info_type`・`serial`・`event_id`・`summary`（概況）・`advice`（防災事項）・`notes`（補足事項）・`last_issue`（「本号限り」なら true）。二値センサーは `headline`・`report_datetime`・`kind`・`until`。

### `jma_weather_text` — 新しい報

新しい報ごとに 1 回流します。キー: `class20_code`・`area_name`・`kind`（`pref` / `region` / `sokuho` / `tide`）・`title`・`headline`・`tags`・`areas`・`info_type`・`serial`・`event_id`・`report_datetime`。`sokuho` には `targets_location`（地点の一次細分区域が対象に入るか）も付きます。起動したときに一覧にすでにある報と、取得に失敗した直後には流しません。

地方の報は、その地方の**すべての地点**で流れます。1 回だけ通知したいときは `class20_code` で絞ってください。

```yaml
automation:
  - alias: 大雨の気象解説情報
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

記録的短時間大雨（`kirokuame`）は、旧形式の府県気象情報に加えて、新しい形式の気象防災速報からも読みます。

## 台風・火山（0.9.0）

台風の暴風域に入る確率・最も近い台風・暴風域と、噴火警戒レベル・降灰を、地点ごとに出します。

| エンティティ | 備考 |
|---|---|
| `sensor.jma_weather_<class20>_typhoon_prob_24h` | 地点の区域が台風の暴風域に入る確率（%、24 時間以内）。台風が複数あれば最大。台風が無ければ 0 |
| `sensor.jma_weather_<class20>_typhoon_prob_5d` | 同じく 5 日以内 |
| `sensor.jma_weather_<class20>_typhoon_distance` | 最も近い台風の中心までの距離（km）。台風が無ければ unknown |
| `binary_sensor.jma_weather_<class20>_typhoon_storm` | 地点がいずれかの台風の暴風域の中なら `on` |
| `sensor.jma_weather_<class20>_volcano_level` | 市町村が対象の火山と、地点から 60 km 以内の火山の、噴火警戒レベルの最大。無ければ 0 |
| `binary_sensor.jma_weather_<class20>_ashfall` | やや多量以上の降灰予報（新しい形式では 0.1mm 以上）か、火山灰警報・注意報が市町村に出ている間 `on` |

属性: 距離のセンサーは `number`・`name`・`name_kana`・`class`・`pressure`・`max_wind`・`location`・`storm_radius_km`・`report_datetime`・`others`（ほかの台風）。確率は `by_typhoon`・`report_datetime`。レベルは `volcanoes`（火山ごとに `relation` が `target`（市町村が対象）か `nearby`（60 km 以内）、`level`・`keyword`・`action`・`distance_km`）。降灰は `amount`・`volcano`・`until`・`source`（`forecast` / `warning`）。

### `jma_weather_typhoon` — 台風の変化

キー: `class20_code`・`area_name`・`kind`・`event_id`・`number`・`name`・`report_datetime`・`distance_km`。`kind` は `formed`（台風になった）・`warning_area`（予報の暴風警戒域が新しく地点にかかった。`eta` に最初にかかる予報の時刻）・`storm_entered`・`storm_left`。

### `jma_weather_volcano` — 噴火警報・噴火速報・降灰

キー: `class20_code`・`area_name`・`kind`・`volcano`・`volcano_code`・`info_type`・`report_datetime`・`headline`。`kind` は `warning`（`level`・`last_level`・`condition`）・`eruption`（噴火速報。市町村が対象か火山が 60 km 以内）・`ashfall`（降灰予報の速報・詳細か火山灰警報・注意報。`amount`）。

```yaml
automation:
  - alias: 台風の暴風域に入った
    triggers:
      - trigger: event
        event_type: jma_weather_typhoon
        event_data:
          class20_code: "1310100"
          kind: storm_entered
    actions:
      - action: notify.mobile_app
        data:
          message: "台風{{ trigger.event.data.number }}号の暴風域に入りました"
```

> **注:** 台風の電文がどの配信に流れるかは、台風が出ている時期に実物で確かめていません（気象庁の見本で作っています）。火山灰警報・注意報は新しい制度で、名前は仮称です。

## 指定河川洪水予報（0.10.0）

国や都道府県が指定した川の洪水予報（レベル２氾濫注意報〜レベル５氾濫特別警報）の電文を、地点ごとに受けます（2 分ごと）。

- **受ける川:** オプションの「指定河川洪水予報で見張る川」が空なら、電文が挙げる府県予報区に地点の府県が入っている川をすべて受けます。川を選ぶと、府県にかかわらず選んだ川だけを受けます。
- 1 本の川の電文が複数の府県を挙げることがあります（例: 筑後川上中流部は福岡県・佐賀県・大分県）。府県で受けると、同じ県の離れた川も入るので、近くの川だけにしたいときは川を選んでください。

| エンティティ | 値 |
|---|---|
| `sensor.jma_weather_<class20>_kozui_level` | 対象の川の段階の最大。0 なし、2 氾濫注意、3 氾濫警戒、4 氾濫危険、5 氾濫発生。取れないときは unknown |
| `binary_sensor.jma_weather_<class20>_kozui`（既存） | 対象の川のどれかがレベル２以上なら `on`（旧形式の洪水警報・注意報でも `on`） |

属性: `kozui_level` は `rivers`（発表中の川ごとに `code`・`name`・`level`・`kind`・`condition`・`headline`・`report_datetime`）・`mode`（`prefecture` / `selected`）・`watched`（選んだ川）。`kozui` の binary_sensor にも `rivers` があり、`level`・`status` は警報に従います。川だけで on のときは最も高い川を示します（`status` は川の種類。例「レベル２氾濫注意報」）。
48 時間より新しい電文が無い川は、発表中から外します。取得に失敗している間、`kozui_level` は unknown になりますが、`kozui` の binary_sensor は最後に取れた川の状態を保ちます。

E のキキクルの `ks_river` は地図のデータ（ナウキャストの点の近くの区間）で、こちらは電文です。

### `jma_weather_kozui` — 新しい電文

対象の川に電文が出るたびに流します（新規・継続・解除・訂正・取消）。キー: `class20_code`・`area_name`・`river_code`・`river_name`・`level`・`previous`・`direction`（`up` / `down` / `same`）・`kind`・`kind_code`・`condition`・`info_type`・`headline`・`report_datetime`・`mode`。
起動直後の最初の取得と、失敗の直後の最初の取得では流しません（その間に出た電文はセンサーには入ります。見逃したくないときは `kozui_level` の状態の変化もきっかけにしてください）。取消では `level` が 0 になります。

```yaml
automation:
  - alias: 近くの川が氾濫警戒以上
    triggers:
      - trigger: event
        event_type: jma_weather_kozui
        event_data:
          class20_code: "4120100"
          direction: up
    conditions:
      - "{{ trigger.event.data.level >= 3 }}"
    actions:
      - action: notify.mobile_app
        data:
          message: "{{ trigger.event.data.river_name }}: {{ trigger.event.data.headline }}"
```

> **注:** 気象庁の配信の電文は見出しだけで、水位・雨量・浸水が想定される地区は入っていません。訂正・取消の電文は実物を確かめていません。

## 複数地点

統合を地点ごとに複数追加します（1 エントリー = 1 地点）。同一府県内の別地点も独立エントリーとして登録でき、エンティティ・デバイスは衝突しません（市町村コードで一意化）。

## オートメーション例

```yaml
automation:
  - alias: 雷注意報が出たら通知
    triggers:
      - trigger: state
        entity_id: binary_sensor.jma_weather_1310100_kaminari
        to: "on"
    actions:
      - action: notify.mobile_app
        data:
          message: "千代田区に雷注意報が発表されました"
```

## データ出典・免責

データ：気象庁 防災情報（`https://www.jma.go.jp/bosai/`）。本プロジェクトは気象庁が提供・公認するものではありません。

## ロードマップ

- 気象庁の主な情報はひととおり入りました。

## 開発

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements-test.txt
./.venv/bin/pytest tests/ -q
```

## ライセンス

MIT License © 2026 yhi264
