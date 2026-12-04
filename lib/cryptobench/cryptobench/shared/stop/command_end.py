"""CommandEnd: one command's run, its step, and how both end: the exit, the failure line, run_end's outcome and the --outcome file."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable

from cryptobench.shared.log.attach import command_run, nested
from cryptobench.shared.log.event import LOG
from . import outcome_file
from .ending import FAILED, OK, Ending, ending_of, precedence
from .exit_line import BUG_CODE, INTERRUPTED, bug_line, exit_line, outcome_of


class CommandEnd:
    """A bug's traceback is on stderr unless a bug.log holds it. outcome: where the run's ending is written, None for none."""

    def __init__(self, outcome: Path | None = None):
        self.outcome = outcome

    def event_of(self, error: BaseException) -> str:
        return LOG

    def on_failed(self, error: BaseException) -> None:
        """Before the failure's line."""

    def subject(self):
        """What the step works on, built inside the run so its failures end the command as the step's do; its endings join the outcome."""
        return None

    def outcome_fields(self, subject) -> dict:
        return {}

    def run(self, step: Callable[[object], object]) -> int:
        """The exit of the ending the outcome records: the subject's endings and the step's own, by precedence; a nested command's interrupt
        or bug goes on to its caller."""
        with command_run() as run:
            subject = None
            try:
                subject = self.subject()
                code = step(subject)
            except (Exception, KeyboardInterrupt) as error:
                run.outcome = outcome_of(error)
                if nested() and run.outcome in (INTERRUPTED, BUG_CODE):
                    raise
                self.on_failed(error)
                own = replace(ending_of(error, exit=exit_line(error, event=self.event_of(error), trace=True)), logged=True, error=None)
                endings = _endings(subject)
                if any(e.error is error for e in endings):
                    own = None
            else:
                code = code if isinstance(code, int) else 0
                run.outcome = "ok" if code == 0 else f"exit {code}"
                own, endings = Ending(OK, logged=True) if code == 0 else Ending(FAILED, exit=code, logged=True), _endings(subject)
            return self._written(precedence([*endings, *([own] if own else [])]), subject)

    def _written(self, ending: Ending, subject) -> int:
        if self.outcome is None:
            return ending.exit
        try:
            outcome_file.write(self.outcome, ending, self.outcome_fields(subject))
        except Exception as error:
            return precedence([ending, replace(ending_of(error, exit=bug_line(error, trace=True)), logged=True)]).exit
        return ending.exit


def _endings(subject) -> list[Ending]:
    return list(subject.endings) if subject is not None else []
