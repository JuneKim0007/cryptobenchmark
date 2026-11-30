"""Logging state a command sets for its process (handlers, levels, the tty, the event sink), saved before a test and put back after it."""
import logging
from contextlib import contextmanager

from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.emit import LOGGER
from cryptobench.shared.log.tty import TTY


@contextmanager
def isolate(monkeypatch):
    """Yields named(*names, clear=False): each named logger and the event logger kept as they are now; clear drops their handlers but the
    tty's. The first named logger is returned. On exit the sink is closed and every kept logger and the tty level restored."""
    kept, tty = {}, TTY.level
    monkeypatch.delenv(log_attach.RUN_ENV, raising=False)

    def named(*names, clear=False):
        loggers = [logging.getLogger(name) for name in names]
        for logger in (*loggers, LOGGER):
            kept.setdefault(logger, (list(logger.handlers), logger.level))
        for logger in loggers if clear else ():
            logger.handlers[:] = [h for h in logger.handlers if h is TTY]
        return loggers[0] if loggers else LOGGER
    try:
        yield named
    finally:
        log_attach.SINK.close()
        for logger, (handlers, level) in kept.items():
            logger.handlers[:] = handlers
            logger.setLevel(level)
        TTY.level = tty
