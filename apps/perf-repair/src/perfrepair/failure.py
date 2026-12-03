"""The failures every command reports as one `error: ...` line and its code's exit, through exit_line, instead of a traceback."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.errors.failures import AgentFailed, BenchmarkRunError, GateError
from cryptobench.shared.errors.halt import Halt
from .validation.failed import ValidationFailed
from cryptobench.shared.log.event import ERROR, LOG
from cryptobench.shared.log.attach import nested
from cryptobench.shared.stop.command_end import CommandEnd
from cryptobench.shared.stop.exit_line import coded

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


class PerfRepairEnd(CommandEnd):

    def event_of(self, error: BaseException) -> str:
        # a Halt's finding is its record already; a nested command's caller records its failure
        return LOG if isinstance(error, (Halt, KeyboardInterrupt)) or nested() else ERROR

    def on_failed(self, error: BaseException) -> None:
        global _last
        if not isinstance(error, KeyboardInterrupt) and coded(error):
            _last = Failed(code_of(error), error.detail, error) if isinstance(error, Halt) else Failed(code_of(error), str(error))

    def outcome_of(self, error: BaseException, code: int) -> str:
        return "interrupted" if isinstance(error, KeyboardInterrupt) else "failed" if coded(error) else "bug"


def reported(step: Callable[[], object]) -> int:
    """step as a command, ended by PerfRepairEnd."""
    return PerfRepairEnd(trace=None).run(step)
