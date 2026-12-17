import logging

from custom_components.jma_weather.failures import FailureLog


def test_warn_once_then_give_up(caplog):
    log = FailureLog(logging.getLogger("jma_test_failures"), warn_after=3, give_up_after=6)
    with caplog.at_level(logging.WARNING, logger="jma_test_failures"):
        results = [log.failed("k", "a.xml") for _ in range(6)]
    assert results == [False] * 5 + [True]
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "a.xml" in warns[0].getMessage()
    log.ok("k")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="jma_test_failures"):
        assert log.failed("k", "a.xml") is False
    assert not caplog.records


def test_no_give_up_and_prune(caplog):
    log = FailureLog(logging.getLogger("jma_test_failures"), warn_after=2, give_up_after=None)
    assert [log.failed("a", "x") for _ in range(5)] == [False] * 5
    log.prune({"b"})
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="jma_test_failures"):
        log.failed("a", "x")
        log.failed("a", "x")
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
