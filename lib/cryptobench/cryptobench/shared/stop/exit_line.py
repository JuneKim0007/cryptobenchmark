"""exit_line(): the one failure line a command ends with, and its exit: a coded error its code's class, a failed child subprocess_failed,
an interrupt `interrupted` with its signal, anything else a bug with its traceback in the record."""
from __future__ import annotations

import signal
import subprocess
import sys
import traceback

from cryptobench.shared.errors.coded import Coded, code_in, code_of
from cryptobench.shared.errors.glossary import codes, exit_of
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.attach import bug_log
from cryptobench.shared.log.crypto_log import coded_parts, process_log
from cryptobench.shared.log.event import BUG, LOG
from cryptobench.shared.log.levels import CRYPTO_ERROR
from cryptobench.shared.log.tty import dump

INTERRUPTED, BUG_CODE, SUBPROCESS_FAILED = "interrupted", "bug", "subprocess_failed"


def coded(error: BaseException) -> bool:
    """An error that declares a glossary code (Coded, a Halt, a `.code` codes.yaml holds), starts with one or is a failed child's; an
    HTTPError's status is no code."""
    return isinstance(error, (Coded, subprocess.CalledProcessError)) \
        or not isinstance(error, SystemExit) and code_of(error) in codes() or code_in(str(error)) in codes()


def outcome_of(error: BaseException) -> str:
    """How a failure ended what it left: interrupted, failed (a coded error) or bug; the one classifier."""
    return INTERRUPTED if isinstance(error, KeyboardInterrupt) else "failed" if coded(error) else BUG_CODE


def signal_name(signum: int) -> str:
    return signal.Signals(signum).name


def exit_line(error: BaseException, *, event: str = LOG, trace: bool | None = False) -> int:
    """Logs the line once at ERROR and returns the exit; trace: a bug's traceback also on stderr, None when no bug.log holds it."""
    ended = outcome_of(error)
    if ended == BUG_CODE:
        return bug_line(error, trace=trace)
    if ended == INTERRUPTED:
        signum = getattr(error, "signum", signal.SIGINT)
        process_log.crypto_log(CRYPTO_ERROR, INTERRUPTED, f"stopped by {signal_name(signum)}; next: {codes()[INTERRUPTED]['next']}",
                               event=event, stage="run", step="error", data={"signal": signal_name(signum)})
        return exit_of(INTERRUPTED, signum)
    if isinstance(error, subprocess.CalledProcessError):
        process_log.crypto_log(CRYPTO_ERROR, SUBPROCESS_FAILED, f"{' '.join(map(str, error.cmd))[:300]} exited {error.returncode}",
                               event=event, stage="run", step="error")
        return exit_of(SUBPROCESS_FAILED)
    code, detail = coded_parts(str(error))
    own = code_of(error)
    # a code the failure carries apart from its words is the record's
    if own and own != code:
        code, detail = None, str(error)
    process_log.crypto_log(CRYPTO_ERROR, code, detail, event=event, stage="run", step="error", data={"code": own} if own else None)
    return getattr(error, "exit", None) or exit_of(own or code)


def bug_line(error: BaseException, *, trace: bool | None = False) -> int:
    """An uncoded failure: `bug: <Type>: <message>`, its traceback in the record and in bug.log where the command keeps one."""
    text = "".join(traceback.format_exception(error))
    where = bug_log()
    # before the line: a reader of the last lines finds the error: line last
    if trace or trace is None and where is None:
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
