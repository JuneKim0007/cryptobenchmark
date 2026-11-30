import logging
import sys

import pytest

from cryptobench.shared.log.emit import LOGGER
from testkit.capture import exit_of, log_records


def test_events_and_lines_are_kept_apart_and_the_logger_level_restored():
    from cryptobench.shared.log.emit import LINE_ATTR
    level = LOGGER.level
    with log_records("lines") as lines, log_records("events") as events:
        LOGGER.info("shown", extra={LINE_ATTR: True})
        LOGGER.info("plain")
    assert lines == ["shown"] and events == [] and LOGGER.level == level


def test_into_interleaves_with_the_test_s_own_list():
    from cryptobench.shared.log.emit import LINE_ATTR
    seen = ["echo"]
    with log_records("lines", into=seen):
        LOGGER.warning("logged", extra={LINE_ATTR: True})
    assert seen == ["echo", "logged"]


@pytest.mark.parametrize("body, code", [(lambda: None, 0), (lambda: sys.exit(3), 3), (lambda: sys.exit(None), 0), (lambda: sys.exit("x"), "x")],
                         ids=["returns", "exits-3", "exits-none", "exits-text"])
def test_exit_of(body, code):
    assert exit_of(body) == code


def test_isolated_logging_puts_every_named_logger_back(isolated_logging):
    logger = isolated_logging("testkit.probe", clear=True)
    logger.addHandler(logging.NullHandler())
    logger.setLevel(logging.ERROR)
    assert logger is logging.getLogger("testkit.probe")
