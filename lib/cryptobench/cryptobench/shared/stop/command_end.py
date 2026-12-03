"""CommandEnd: one command's run, its step, and how both end: the exit, the failure line and run_end's outcome."""
from __future__ import annotations

import subprocess
from typing import Callable

from cryptobench.shared.log.attach import command_run, nested
from cryptobench.shared.log.event import LOG
from .exit_line import coded, exit_line


def outcome_of(error: BaseException) -> str:
    """run_end's word for a failure, as its exit_line says it: interrupted, failed (a coded error or a failed child) or bug."""
    if isinstance(error, KeyboardInterrupt):
        return "interrupted"
    return "failed" if coded(error) or isinstance(error, subprocess.CalledProcessError) else "bug"


class CommandEnd:
    """trace: exit_line's, a bug's traceback on stderr too."""

    def __init__(self, trace: bool | None):
        self.trace = trace

    def event_of(self, error: BaseException) -> str:
        return LOG

    def on_failed(self, error: BaseException) -> None:
        """Before the failure's line."""

    def run(self, step: Callable[[], object]) -> int:
        """step's exit code when it returns one, else 0; a failure is its exit_line and exit; an interrupt is the outermost command's to report."""
        with command_run() as run:
            try:
                code = step()
            except (Exception, KeyboardInterrupt) as error:
                if isinstance(error, KeyboardInterrupt) and nested():
                    raise
                run.outcome = outcome_of(error)
                self.on_failed(error)
                return exit_line(error, event=self.event_of(error), trace=self.trace)
            code = code if isinstance(code, int) else 0
            run.outcome = "ok" if code == 0 else f"exit {code}"
            return code
