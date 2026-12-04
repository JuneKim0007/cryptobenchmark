"""The failures every command reports as one `error: ...` line and its code's exit, through exit_line, instead of a traceback."""
from __future__ import annotations

from typing import Callable

from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.log.event import ERROR, LOG
from cryptobench.shared.stop.command_end import CommandEnd


class PerfRepairEnd(CommandEnd):

    def event_of(self, error: BaseException) -> str:
        # a Halt's finding is its record already
        return LOG if isinstance(error, (Halt, KeyboardInterrupt)) else ERROR


def reported(step: Callable[[], object]) -> int:
    """step as a command, ended by PerfRepairEnd."""
    return PerfRepairEnd().run(lambda _subject: step())
