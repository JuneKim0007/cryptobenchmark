"""The failures every command reports as one `error: ...` line and its code's exit, through exit_line, instead of a traceback."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.errors.failures import AgentFailed, BenchmarkRunError, GateError
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.errors.validation import ValidationFailed
from cryptobench.shared.log.event import ERROR, LOG
from cryptobench.shared.log.attach import command_run, nested
from cryptobench.shared.stop.exit_line import coded, exit_line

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


def reported(step: Callable[[], object]) -> int:
    """step's exit code when it returns one, else 0; a failure is its exit_line and exit; an interrupt is the outermost command's to report."""
    global _last
    with command_run() as run:
        try:
            code = step()
        except KeyboardInterrupt as e:
            if nested():
                raise
            run.outcome = "interrupted"
            return exit_line(e)
        except Exception as e:
            run.outcome = "failed" if coded(e) else "bug"
            if coded(e):
                _last = Failed(code_of(e), e.detail, e) if isinstance(e, Halt) else Failed(code_of(e), str(e))
            # a Halt's finding is its record already; a nested command's caller records its failure
            return exit_line(e, event=LOG if isinstance(e, Halt) or nested() else ERROR, trace=None)
        code = code if isinstance(code, int) else 0
        run.outcome = "ok" if code == 0 else f"exit {code}"
        return code
