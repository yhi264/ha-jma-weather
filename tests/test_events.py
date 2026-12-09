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


def test_changed_same_strength():
    ev = diff_warnings(A(W("99")), A(W("98")))
    assert [(e["group"], e["change"]) for e in ev] == [("unknown", "changed")]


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

def _info(dosha_rdt="", dosha_type="", active=False):
    empty = {"active": False, "info_type": "", "report_datetime": "", "headline": ""}
    return {
        "doshakei": {"active": active, "info_type": dosha_type,
                     "report_datetime": dosha_rdt, "headline": "h", "target_areas": ["x"]},
        "tatsumaki": {**empty, "valid_until": ""},
        "kirokuame": dict(empty),
    }


def test_info_first_fetch_silent():
    assert diff_info(None, _info(RDT, "発表", True)) == []


def test_info_new_report():
    ev = diff_info(_info(), _info(RDT, "発表", True))
    assert len(ev) == 1
    assert ev[0]["kind"] == "doshakei" and ev[0]["active"] is True
    assert ev[0]["target_areas"] == ["x"] and ev[0]["report_datetime"] == RDT


def test_info_same_report_no_event():
    assert diff_info(_info(RDT, "発表", True), _info(RDT, "発表", True)) == []


def test_info_cleared_report_is_event():
    ev = diff_info(_info(RDT, "発表", True), _info("2026-12-09T12:00:00+09:00", "解除", False))
    assert len(ev) == 1 and ev[0]["active"] is False and ev[0]["info_type"] == "解除"


def test_info_empty_report_silent():
    assert diff_info(_info(RDT, "発表", True), _info()) == []
