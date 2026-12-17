from custom_components.jma_weather.const import code_info
from custom_components.jma_weather.events import diff_info, diff_warnings

RDT = "2026-12-09T10:00:00+09:00"


def W(code, level=None, status="発表"):
    return {"code": code, "name": code_info(code)[0], "level": level, "status": status}


def A(*warnings):
    return {"A": {"warnings": list(warnings), "report_datetime": RDT}}


def test_issued():
    ev = diff_warnings(A(), A(W("14")))
    assert ev == [{
        "class20_code": "A", "group": "kaminari", "phenomenon": "雷",
        "change": "issued", "before": None,
        "after": {"code": "14", "name": "雷注意報", "kind": "注意報", "level": None},
        "report_datetime": RDT,
    }]


def test_upgraded_by_kind():
    ev = diff_warnings(A(W("10", 2)), A(W("03", 3)))
    assert [e["change"] for e in ev] == ["upgraded"]
    assert ev[0]["before"]["code"] == "10" and ev[0]["after"]["kind"] == "警報"


def test_upgraded_by_level_same_kind():
    ev = diff_warnings(A(W("03", 3)), A(W("03", 4)))
    assert [e["change"] for e in ev] == ["upgraded"]


def test_downgraded():
    ev = diff_warnings(A(W("03", 3)), A(W("10", 2)))
    assert [e["change"] for e in ev] == ["downgraded"]


def test_unknown_code_swap_is_clear_and_issue():
    ev = diff_warnings(A(W("99")), A(W("98")))
    assert sorted((e["group"], e["change"]) for e in ev) == [
        ("unknown_98", "issued"), ("unknown_99", "cleared")]


def test_cleared():
    ev = diff_warnings(A(W("14")), A())
    assert len(ev) == 1
    assert ev[0]["change"] == "cleared" and ev[0]["after"] is None
    assert ev[0]["before"]["code"] == "14"


def test_continuing_no_event():
    assert diff_warnings(A(W("14", status="発表")), A(W("14", status="継続"))) == []


def test_area_not_in_prev_skipped():
    assert diff_warnings({}, A(W("14"))) == []


def test_special_is_upgrade_not_separate():
    ev = diff_warnings(A(W("10")), A(W("33", 5)))
    assert len(ev) == 1
    assert ev[0]["group"] == "ooame" and ev[0]["change"] == "upgraded"
    assert ev[0]["after"]["kind"] == "特別警報"


def test_multiple_groups_independent():
    ev = diff_warnings(A(W("14")), A(W("14"), W("15")))
    assert [(e["group"], e["change"]) for e in ev] == [("kyoufuu", "issued")]


# --- diff_info ---

def _info(rdt="", info_type="", active=False):
    empty = {"active": False, "info_type": "", "report_datetime": "", "headline": ""}
    return {
        "tatsumaki": {"active": active, "info_type": info_type, "report_datetime": rdt,
                      "headline": "h", "valid_until": "", "target_areas": ["x"]},
        "kirokuame": dict(empty),
    }


def test_info_first_fetch_silent():
    assert diff_info(None, _info(RDT, "発表", True)) == []


def test_info_new_report():
    ev = diff_info(_info(), _info(RDT, "発表", True))
    assert len(ev) == 1
    assert ev[0]["kind"] == "tatsumaki" and ev[0]["active"] is True
    assert ev[0]["target_areas"] == ["x"] and ev[0]["report_datetime"] == RDT


def test_info_same_report_no_event():
    assert diff_info(_info(RDT, "発表", True), _info(RDT, "発表", True)) == []


def test_info_cleared_report_is_event():
    ev = diff_info(_info(RDT, "発表", True), _info("2026-12-09T12:00:00+09:00", "解除", False))
    assert len(ev) == 1 and ev[0]["active"] is False and ev[0]["info_type"] == "解除"


def test_info_empty_report_silent():
    assert diff_info(_info(RDT, "発表", True), _info()) == []


# --- final review fixes ---
import datetime as _dt
import pathlib as _pl

from custom_components.jma_weather.bosai_parse import parse_kirokuame
from custom_components.jma_weather.events import merge_info_last


def test_kirokuame_normal_fuken_no_event():
    xml = (_pl.Path(__file__).parent / "fixtures" / "fuken_normal.xml").read_text(encoding="utf-8")
    now = _dt.datetime(2026, 6, 7, 12, 10, tzinfo=_dt.timezone(_dt.timedelta(hours=9)))
    curr = _info()
    curr["kirokuame"] = parse_kirokuame(xml, now)
    assert diff_info(_info(), curr) == []


def test_info_reappear_after_rolloff_no_refire():
    a = _info(RDT, "発表", True)
    last = merge_info_last(None, a)
    assert diff_info(last, _info()) == []
    last = merge_info_last(last, _info())
    assert diff_info(last, a) == []


def test_info_older_report_no_event():
    last = merge_info_last(None, _info("2026-12-09T12:00:00+09:00", "発表", True))
    assert diff_info(last, _info("2026-12-09T10:00:00+09:00", "発表", True)) == []


def test_unknown_codes_are_separate_groups():
    ev = diff_warnings(A(W("99")), A(W("99"), W("98")))
    assert [(e["group"], e["change"]) for e in ev] == [("unknown_98", "issued")]


def _kiro(source, rdt):
    return {"kirokuame": {"active": True, "info_type": "発表", "report_datetime": rdt,
                          "headline": "h", "source": source},
            "tatsumaki": _info()["tatsumaki"]}


def test_kirokuame_cross_format_dedup():
    prev = _kiro("VPFJ50", "2026-12-09T12:20:00+09:00")
    assert diff_info(prev, _kiro("VPBS50", "2026-12-09T12:25:00+09:00")) == []
    ev = diff_info(prev, _kiro("VPBS50", "2026-12-09T12:40:00+09:00"))
    assert len(ev) == 1 and ev[0]["source"] == "VPBS50"


def test_kirokuame_dedup_anchors_on_fired_report():
    """抑えた報は次の報の比較の基準にしない（形式ごとに 1 通ずつ届く 2 つの報は 2 回流す）。"""
    last = merge_info_last(None, _kiro("VPFJ50", "2026-12-09T12:00:00+09:00"))
    fired = []
    for source, rdt in (
        ("VPFJ50", "2026-12-09T12:20:00+09:00"),
        ("VPBS50", "2026-12-09T12:21:00+09:00"),
        ("VPFJ50", "2026-12-09T12:27:00+09:00"),
        ("VPBS50", "2026-12-09T12:28:00+09:00"),
    ):
        curr = _kiro(source, rdt)
        for _ in range(2):  # the same report comes back on the next poll
            fired += [e["report_datetime"] for e in diff_info(last, curr)]
            last = merge_info_last(last, curr)
        assert "_absorbed" not in curr["kirokuame"]
    assert fired == ["2026-12-09T12:20:00+09:00", "2026-12-09T12:27:00+09:00"]
