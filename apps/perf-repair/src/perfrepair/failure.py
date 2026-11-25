"""The failures every command reports as one `error: ...` line and its code's exit, instead of a traceback."""
from __future__ import annotations

import logging
import sys
import traceback
from dataclasses import dataclass
from typing import Callable

from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.errors.failures import AgentFailed, BenchmarkRunError, GateError
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.errors.validation import ValidationFailed
from cryptobench.shared.log.event import BUG, ERROR
from cryptobench.shared.log.attach import bug_log, command_run, nested
from cryptobench.shared.log.emit import emit
from cryptobench.shared.log import stdout
from cryptobench.shared.stop.codes import CODES

# ValueError covers JSON and YAML parse errors and every coded error (InputError, CatalogMismatch, ...)
FAILURES = (Halt, ValidationFailed, ValueError, OSError, GateError, BenchmarkRunError, AgentFailed)


@dataclass(frozen=True)
class Failed:
    code: str | None
    detail: str
    halt: Halt | None = None


_last: Failed | None = None


def last_failure() -> Failed | None:
    """The coded failure of the last command run in-process, taken once: its caller's line carries it."""
    global _last
    found, _last = _last, None
    return found


def record_bug(e: Exception) -> None:
    """Anything not coded is a bug: its traceback goes to bug.log, or to stderr before the device folder is known."""
    trace = traceback.format_exc()
    emit("run", "bug", BUG, outcome="bug", detail=f"{type(e).__name__}: {e}", data={"traceback": trace},
         level=logging.ERROR)
    where = bug_log()
    stdout.say(stdout.ERROR, f"bug: {type(e).__name__}: {e}" + (f"; traceback in {where}" if where else ""), file=sys.stderr)
    if where is None:
        print(trace, file=sys.stderr, end="")


def _failed(e: Exception) -> int:
    """A Halt's event is written; another coded failure is one error event, left to the caller when it runs in-process."""
    global _last
    code = code_of(e)
    if not isinstance(e, Halt) and not nested():
        emit("run", "error", ERROR, outcome="error", detail=str(e), data={"code": code} if code else {})
    stdout.say(stdout.ERROR, e, file=sys.stderr)
    _last = Failed(code, e.detail, e) if isinstance(e, Halt) else Failed(code, str(e))
    return e.exit if isinstance(e, Halt) else CODES[code].exit if code in CODES else 1


def reported(step: Callable[[], object]) -> int:
    """step's exit code when it returns one, else 0; a FAILURES exception is `error: <it>` on stderr and its code's exit."""
    with command_run() as run:
        try:
            code = step()
        except FAILURES as e:
            run.outcome = "error"
            return _failed(e)
        except Exception as e:
            record_bug(e)
            run.outcome = "bug"
            return 1
        code = code if isinstance(code, int) else 0
        run.outcome = "ok" if code == 0 else f"exit {code}"
        return code
