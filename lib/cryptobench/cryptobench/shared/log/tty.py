"""The tty target: each log line rendered by stdout.tty_line at its own threshold, errors on stderr and the rest on info_stream (stdout, where the runner's
readers find them; a command whose stdout is its answer names stderr); structured events stay off it."""
from __future__ import annotations

import logging
import sys

from .emit import EVENT_ATTR, LINE_ATTR, LOGGER
from .levels import CRYPTO_ERROR, CRYPTO_INFO
from .stdout import tty_line


class Tty(logging.Handler):

    def __init__(self):
        super().__init__(CRYPTO_INFO)
        self.info_stream = "stdout"
        self.addFilter(lambda record: getattr(record, LINE_ATTR, False) or not hasattr(record, EVENT_ATTR))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            # the current stream per record, so a replaced stdout or stderr (tests, a guide calling a command) still receives it
            stream = getattr(sys, "stderr" if record.levelno >= CRYPTO_ERROR else self.info_stream)
            stream.write(tty_line(record.levelno, record.getMessage()) + "\n")
            stream.flush()
        except Exception:
            self.handleError(record)


TTY = Tty()
LOGGER.addHandler(TTY)
LOGGER.setLevel(CRYPTO_INFO)


def set_tty_level(level: int) -> None:
    """The library logger is lowered to the lowest threshold any target asked for; crypto_log tests it before formatting."""
    TTY.setLevel(level)
    LOGGER.setLevel(min(level, LOGGER.level))


def tty_level() -> int:
    return TTY.level
