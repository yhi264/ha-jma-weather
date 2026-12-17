"""キキクルの解析（HA 非依存）。"""
from kikikuru_fake import latlon_to_tile_xy, mvt, offset

from custom_components.jma_weather.kikikuru_parse import (
    RISK_COLORS,
    alert_level,
    decode_mvt,
    dist_point_segment_km,
    geojson_lines,
    level_label,
    max_level_near,
    risk_time,
    tile_xy_to_latlon,
    tiles_for_radius,
)
from custom_components.jma_weather.nowcast_parse import classify, tile_pixel

OITA = (33.2382, 131.6126)


def test_risk_time_immed0():
    rows = [
        {"basetime": "20261210000000", "member": "none", "validtime": "20261210000000"},
        {"basetime": "20261210055000", "member": "immed1", "validtime": "20261210055000"},
        {"basetime": "20261210060000", "member": "immed0", "validtime": "20261210060000"},
    ]
    assert risk_time(rows) == ("20261210060000", "immed0", "20261210060000")
    assert risk_time(rows[:2]) is None
    assert risk_time([]) is None


def test_classify_risk():
    assert classify((255, 40, 0, 255), RISK_COLORS) == 2
    assert classify((170, 0, 170, 255), RISK_COLORS) == 3
    assert classify((242, 231, 0, 255), RISK_COLORS) == 1
    assert classify((12, 0, 12, 255), RISK_COLORS) == 4
    assert classify((255, 255, 255, 255), RISK_COLORS) == 0
    assert classify((0, 0, 0, 0), RISK_COLORS) == 0
    assert classify((0, 255, 0, 255), RISK_COLORS) is None


def test_decode_mvt_line():
    data = mvt({
        "flood": [({"level": 3, "type": "nation"}, [[(0, 0), (4096, 0)], [(0, 2048), (2048, 2048), (2048, 4096)]])],
        "other": [({"level": 4}, [[(0, 0), (10, 10)]])],
    })
    feats = decode_mvt(data, "flood")
    assert len(feats) == 1
    props, parts = feats[0]
    assert props == {"level": 3, "type": "nation"}
    assert parts == [[(0.0, 0.0), (1.0, 0.0)], [(0.0, 0.5), (0.5, 0.5), (0.5, 1.0)]]


def test_decode_mvt_value_types():
    data = mvt({"flood": [({"a": "x", "b": 1.5, "c": -2, "d": True}, [[(0, 0), (1, 1)]])]})
    props, _ = decode_mvt(data, "flood")[0]
    assert props == {"a": "x", "b": 1.5, "c": -2, "d": True}


def test_decode_mvt_empty():
    assert decode_mvt(b"", "flood") == []


def test_tile_xy_to_latlon_roundtrip():
    x, y, ix, iy = latlon_to_tile_xy(*OITA, 10)
    lat, lon = tile_xy_to_latlon(10, x, y, ix / 4096, iy / 4096)
    assert abs(lat - OITA[0]) < 1e-3 and abs(lon - OITA[1]) < 1e-3


def test_tiles_for_radius():
    tiles = tiles_for_radius(*OITA, 2.0, 10)
    x, y, _, _ = tile_pixel(*OITA, 10)
    assert tiles[0] == (x, y)
    assert 1 <= len(tiles) <= 4
    assert len(set(tiles)) == len(tiles)


def test_segment_crossing_counts():
    a = offset(*OITA, 0.5, -3.0)
    b = offset(*OITA, 0.5, 3.0)
    assert abs(dist_point_segment_km(*OITA, a, b) - 0.5) < 0.05
    assert max_level_near([(2, [a, b])], *OITA, 2.0) == 2
    assert max_level_near([(2, [a, b])], *OITA, 0.3) == 0


def test_max_level_near():
    near = [offset(*OITA, 1.0, -0.2), offset(*OITA, 1.0, 0.2)]
    far = [offset(*OITA, 5.0, -0.2), offset(*OITA, 5.0, 0.2)]
    lines = [(1, near), (3, far)]
    assert max_level_near(lines, *OITA, 2.0) == 1
    assert max_level_near(lines, *OITA, 6.0) == 3
    assert max_level_near([], *OITA, 6.0) == 0


def test_geojson_lines():
    doc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"level": 4, "fcstAreaNameJP": "A川"},
         "geometry": {"type": "LineString", "coordinates": [[131.0, 33.0], [131.1, 33.1]]}},
        {"type": "Feature", "properties": {"level": 2},
         "geometry": {"type": "MultiLineString", "coordinates": [[[130.0, 32.0], [130.1, 32.1]], [[1.0, 2.0], [3.0, 4.0]]]}},
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [1.0, 2.0]}},
    ]}
    lines = geojson_lines(doc)
    assert lines == [
        ({"level": 4, "fcstAreaNameJP": "A川"}, [(33.0, 131.0), (33.1, 131.1)]),
        ({"level": 2}, [(32.0, 130.0), (32.1, 130.1)]),
        ({"level": 2}, [(2.0, 1.0), (4.0, 3.0)]),
    ]
    assert geojson_lines({"features": []}) == []


def test_decode_mvt_gzip():
    import gzip
    data = mvt({"flood": [({"level": 2}, [[(0, 0), (4096, 4096)]])]})
    assert decode_mvt(gzip.compress(data), "flood") == decode_mvt(data, "flood")
    assert decode_mvt(gzip.compress(data), "flood")[0][0] == {"level": 2}


def test_alert_level_and_label():
    assert alert_level("land", 0) is None
    assert alert_level("land", None) is None
    assert alert_level("land", 2) == 3
    assert alert_level("river", 1) is None
    assert alert_level("river", 3) == 3
    assert level_label("river", 1) == "段階1"
    assert level_label("land", 1) == "注意"
    assert level_label("land", None) is None
    assert level_label("land", 9) == "9"
