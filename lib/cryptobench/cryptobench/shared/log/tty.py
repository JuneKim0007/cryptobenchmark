"""The tty target: each log line rendered by stdout.tty_line at its own threshold, errors on stderr and the rest on info_stream (stdout, where the runner's
readers find them; a command whose stdout is its answer names stderr); structured events stay off it."""
from __future__ import annotations

import logging
import sys

from .emit import EVENT_ATTR, LINE_ATTR, LOGGER
from .levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO
from .stdout import level_in, tty_line

SHOWN_ATTR = "cryptobench_shown"


class Tty(logging.Handler):

    def __init__(self):
        super().__init__(CRYPTO_INFO)
        self.info_stream = "stdout"
        self.addFilter(lambda record: getattr(record, LINE_ATTR, False) or not hasattr(record, EVENT_ATTR))

    def emit(self, record: logging.LogRecord) -> None:
        # one handler on the library logger and on a root above it: a record is printed once
        if getattr(record, SHOWN_ATTR, False):
            return
        setattr(record, SHOWN_ATTR, True)
        try:
            # the current stream per record, so a replaced stdout or stderr (tests, a guide calling a command) still receives it
            stream = getattr(sys, "stderr" if record.levelno >= CRYPTO_ERROR else self.info_stream)
            stream.write(tty_line(record.levelno, record.getMessage()) + "\n")
            stream.flush()
        except Exception:
            self.handleError(record)


TTY = Tty()
LOGGER.addHandler(TTY)
# the logger passes every level: each target keeps its own threshold on its handler
LOGGER.setLevel(CRYPTO_DEBUG)


def set_tty_level(level: int) -> None:
    TTY.setLevel(level)


def wanted(level: int) -> bool:
    """Whether any target on the library logger's way to the root takes this level: crypto_log's test before it formats."""
    logger = LOGGER
    while logger is not None:
        if any(level >= handler.level for handler in logger.handlers):
            return True
        logger = logger.parent if logger.propagate else None
    return False


def relay(line: str) -> None:
    """A captured child's line as it printed it, at this process's threshold (its label's or code's level, else INFO), on the tty's stream."""
    level, _ = level_in(line)
    level = CRYPTO_INFO if level is None else level
    if level < TTY.level:
        return
    stream = getattr(sys, "stderr" if level >= CRYPTO_ERROR else TTY.info_stream)
    stream.write(line + "\n")
    stream.flush()
