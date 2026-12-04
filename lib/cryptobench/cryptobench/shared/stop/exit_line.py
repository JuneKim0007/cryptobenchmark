"""exit_line(): the one failure line a command ends with, and its exit, both from ending_of(): a coded error its code's class, a failed
child subprocess_failed, an interrupt `interrupted` with its signal, anything else a bug with its traceback in the record."""
from __future__ import annotations

import signal
import sys
import traceback

from cryptobench.shared.errors.glossary import codes, exit_of
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.attach import bug_log
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.event import BUG, LOG
from cryptobench.shared.log.levels import CRYPTO_ERROR
from cryptobench.shared.log.tty import dump
from .ending import BUG_CODE, INTERRUPTED, Ending, ending_of


def signal_name(signum: int) -> str:
    return signal.Signals(signum).name


def exit_line(error: BaseException, *, event: str = LOG, trace: bool = False) -> int:
    """Logs the line once at ERROR and returns the exit; trace: a bug's traceback also on stderr when no bug.log holds it."""
    return said(ending_of(error), error, event=event, trace=trace)


def said(ending: Ending, error: BaseException, *, event: str = LOG, trace: bool = False) -> int:
    """exit_line for an ending already made of error."""
    if ending.kind == BUG_CODE:
        return bug_line(error, trace=trace)
    if ending.kind == INTERRUPTED:
        name = signal_name(getattr(error, "signum", signal.SIGINT))
        process_log.crypto_log(CRYPTO_ERROR, INTERRUPTED, f"stopped by {name}; next: {codes()[INTERRUPTED]['next']}",
                               event=event, stage="run", step="error", data={"signal": name})
        return ending.exit
    process_log.crypto_log(CRYPTO_ERROR, ending.shown, ending.detail, event=event, stage="run", step="error",
                           data={"code": ending.own} if ending.own else None)
    return ending.exit


def bug_line(error: BaseException, *, trace: bool = False) -> int:
    """An uncoded failure: `bug: <Type>: <message>`, its traceback in the record and in bug.log where the command keeps one."""
    text = "".join(traceback.format_exception(error))
    where = bug_log()
    # before the line: a reader of the last lines finds the error: line last
    if trace and where is None:
        dump(text)
    process_log.crypto_log(CRYPTO_ERROR, BUG_CODE, f"{type(error).__name__}: {one_line(error)}" + (f"; traceback in {where}" if where else ""),
                           event=BUG, stage="run", step="bug", data={"traceback": text})
    return exit_of(BUG_CODE)


def ran(main) -> None:
    """A child script's main: bad input or any other failure is its one exit_line and exit, never a bare traceback."""
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        sys.exit(exit_line(error))
