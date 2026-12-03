"""CommandEnd: one command's run, its step, and how both end: the exit, the failure line and run_end's outcome."""
from __future__ import annotations

from typing import Callable

from cryptobench.shared.log.attach import command_run, nested
from cryptobench.shared.log.event import LOG
from .exit_line import exit_line


class CommandEnd:
    """trace: exit_line's, a bug's traceback on stderr too."""

    def __init__(self, trace: bool | None):
        self.trace = trace

    def event_of(self, error: BaseException) -> str:
        return LOG

    def on_failed(self, error: BaseException) -> None:
        """Before the failure's line."""

    def outcome_of(self, error: BaseException, code: int) -> str:
        raise NotImplementedError

    def run(self, step: Callable[[], object]) -> int:
        """step's exit code when it returns one, else 0; a failure is its exit_line and exit; an interrupt is the outermost command's to report."""
        with command_run() as run:
            try:
                code = step()
            except (Exception, KeyboardInterrupt) as error:
                if isinstance(error, KeyboardInterrupt) and nested():
                    raise
                self.on_failed(error)
                code = exit_line(error, event=self.event_of(error), trace=self.trace)
                run.outcome = self.outcome_of(error, code)
                return code
            code = code if isinstance(code, int) else 0
            run.outcome = "ok" if code == 0 else f"exit {code}"
            return code
