"""stop_like_ctrl_c(): a SIGINT, SIGTERM or SIGHUP to this process raises Interrupted, a KeyboardInterrupt that names its signal;
signal_of(): the signal an exit says ended a process."""
from __future__ import annotations

import signal

from cryptobench.shared.errors.glossary import INTERRUPTED, exit_of

# no SIGHUP on Windows
STOP_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))


class Interrupted(KeyboardInterrupt):
    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def interrupt(signum, _frame):
    raise Interrupted(signum)


def signal_of(code: int) -> int | None:
    """A child killed by a signal (-n), or an exit the glossary gives an interrupt by that signal; else None."""
    if code < 0:
        return -code
    return next((int(s) for s in signal.Signals if exit_of(INTERRUPTED, s) == code), None)


def stop_like_ctrl_c() -> None:
    """Ctrl-C, kill and a closed terminal raise Interrupted, so the process stops its children and records a partial run."""
    for number in STOP_SIGNALS:
        signal.signal(number, interrupt)
