"""What a test reads back from the code under test: the records it logged, the exit status it ended with."""
import logging
from contextlib import contextmanager

from cryptobench.shared.log.emit import EVENT_ATTR, LINE_ATTR, LOGGER
from cryptobench.shared.log.sink import to_event

# kind -> which records it keeps, what the list holds of one, the logger level while capturing (None: unchanged)
KINDS = {
    "events": (lambda record: getattr(record, EVENT_ATTR, None) is not None, lambda record: to_event(record, "r1"), logging.DEBUG),
    "lines": (lambda record: getattr(record, LINE_ATTR, False), logging.LogRecord.getMessage, None),
}


@contextmanager
def log_records(kind, into=None):
    """Every event ("events", as the sink would write it, without a device folder) or terminal line ("lines", without its level label)
    the event logger receives inside the block, appended to into (a list the test also writes to) or a new list."""
    marked, kept, level = KINDS[kind]
    found = [] if into is None else into

    class Capture(logging.Handler):
        def emit(self, record):
            if marked(record):
                found.append(kept(record))

    handler, before = Capture(logging.DEBUG), LOGGER.level
    LOGGER.addHandler(handler)
    if level is not None:
        LOGGER.setLevel(level)
    try:
        yield found
    finally:
        LOGGER.removeHandler(handler)
        LOGGER.setLevel(before)


def exit_of(fn, *args, **kwargs):
    """The exit status fn ends with: its SystemExit code (None as 0), or 0 when it returns."""
    try:
        fn(*args, **kwargs)
    except SystemExit as ended:
        return 0 if ended.code is None else ended.code
    return 0
