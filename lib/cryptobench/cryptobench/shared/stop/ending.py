"""Ending: how one part of a run ended, ok, failed, bug or interrupted; ending_of(), an error's; precedence(), the one that decides a run's exit."""
from __future__ import annotations

import signal
import subprocess
from dataclasses import dataclass

from cryptobench.shared.errors.coded import code_in, code_of
from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.errors.halt import Halt
from .exit_line import BUG_CODE, INTERRUPTED, SUBPROCESS_FAILED, outcome_of

OK, FAILED = "ok", "failed"


@dataclass(frozen=True)
class Ending:
    """counts: a failed ending takes part in the exit; logged: its line is written; error: kept only for an unlogged bug or an interrupt."""
    kind: str
    code: str | None = None
    detail: str | None = ""
    step: str | None = None
    exit: int = 0
    counts: bool = True
    logged: bool = False
    halts: bool = False
    error: BaseException | None = None


def ending_of(error: BaseException, *, step: str | None = None, exit: int | None = None, counts: bool = True) -> Ending:
    """exit: the caller's, else 70 for a bug, 128 + the signal for an interrupt, the code's class for a failure; a Halt is logged."""
    kind = outcome_of(error)
    if kind == BUG_CODE:
        return Ending(kind, BUG_CODE, f"{type(error).__name__}: {error}", step, exit or exit_of(BUG_CODE), counts, error=error)
    if kind == INTERRUPTED:
        signum = getattr(error, "signum", signal.SIGINT)
        return Ending(kind, INTERRUPTED, f"stopped by {signal.Signals(signum).name}", step, exit or exit_of(INTERRUPTED, signum), counts,
                      error=error)
    if isinstance(error, Halt):
        code, detail = error.code, error.detail
    elif isinstance(error, subprocess.CalledProcessError):
        code, detail = SUBPROCESS_FAILED, str(error)
    else:
        code = code_of(error) or code_in(str(error))
        detail = str(error).removeprefix(f"{code}: ") if code else str(error)
    return Ending(kind, code, detail, step, exit or getattr(error, "exit", None) or exit_of(code), counts, isinstance(error, Halt))


def precedence(endings) -> Ending:
    """The first interrupt, else the first bug, else the first failure that counts, else ok."""
    for wins in (lambda e: e.kind == INTERRUPTED, lambda e: e.kind == BUG_CODE, lambda e: e.kind == FAILED and e.counts):
        found = next((e for e in endings if wins(e)), None)
        if found is not None:
            return found
    return Ending(OK, logged=True)
