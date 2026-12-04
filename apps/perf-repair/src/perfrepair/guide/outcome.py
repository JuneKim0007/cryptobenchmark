"""--outcome: what the caller of a guide run needs afterwards, the device folder, the run's id, its exit and code, and whether
its device stage is done."""
from __future__ import annotations

from pathlib import Path

from ..failure import Failed
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.stop.exit_line import BUG_CODE, INTERRUPTED
from cryptobench.shared.stop.interrupt import signal_of
from ..run_dir.done_record import DONE
from .state import Guide

def _code(guide: Guide | None, code: int, failure: Failed | None) -> str | None:
    """What explains the exit: the bug for 70, the interrupt for 128 + a signal, else the first stop."""
    if code == exit_of(BUG_CODE):
        return BUG_CODE
    if signal_of(code):
        return INTERRUPTED
    return (guide.stop_code if guide else None) or (failure.code if failure else None)


def write_outcome(path: Path, guide: Guide | None, code: int, failure: Failed | None) -> None:
    write_json(path, {"device": str(guide.device) if guide and guide.device else None,
                      "run": guide.record.id if guide and guide.record else None,
                      "exit": code,
                      "code": _code(guide, code, failure),
                      # a bug after the device stage leaves it done: the facade's guided phase still runs on it
                      "deviceDone": bool(guide and guide.record and guide.record.device_status == DONE)})
