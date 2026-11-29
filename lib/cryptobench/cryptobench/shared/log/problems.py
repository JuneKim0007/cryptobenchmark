"""The run's problems as a log target: bound around the measured route, it appends each very_important record's `<code>: <subject>: <detail>`."""
from __future__ import annotations

import logging
from contextlib import contextmanager

from .emit import EVENT_ATTR, LOGGER
from .sink import to_event
from .text_log import coded_text
from .tiers import TIER_ATTR, VERY_IMPORTANT


class Problems(logging.Handler):

    def __init__(self, lines: list[str]):
        super().__init__(logging.DEBUG)
        self.lines = lines
        self.addFilter(lambda record: hasattr(record, EVENT_ATTR) and getattr(record, TIER_ATTR, None) == VERY_IMPORTANT)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(coded_text(to_event(record, "")))
        except Exception:
            self.handleError(record)


@contextmanager
def kept_in(lines: list[str]):
    """Every very_important record logged inside joins lines, whatever any threshold; the target is gone once the block ends."""
    target = Problems(lines)
    LOGGER.addHandler(target)
    try:
        yield lines
    finally:
        LOGGER.removeHandler(target)
