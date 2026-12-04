"""Ending: how one part of a run ended, ok, failed, bug or interrupted; ending_of(), an error's; precedence(), the one that decides a run's exit."""
from __future__ import annotations

import signal
import subprocess
from dataclasses import dataclass

from cryptobench.shared.errors.coded import Coded, code_in, code_of
from cryptobench.shared.errors.glossary import codes, exit_of
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.log.crypto_log import coded_parts

OK, FAILED, INTERRUPTED, BUG_CODE, SUBPROCESS_FAILED = "ok", "failed", "interrupted", "bug", "subprocess_failed"


def coded(error: BaseException) -> bool:
    """An error that declares a glossary code (Coded, a Halt, a `.code` codes.yaml holds), starts with one or is a failed child's; an
    HTTPError's status is no code."""
    return isinstance(error, (Coded, subprocess.CalledProcessError)) \
        or not isinstance(error, SystemExit) and code_of(error) in codes() or code_in(str(error)) in codes()


def outcome_of(error: BaseException) -> str:
    """How a failure ended what it left: interrupted, failed (a coded error) or bug; the one classifier."""
    return INTERRUPTED if isinstance(error, KeyboardInterrupt) else FAILED if coded(error) else BUG_CODE


@dataclass(frozen=True)
class Ending:
    """counts: a failed ending takes part in the exit; logged: its line is written; error: kept only for an unlogged bug or an interrupt;
    own: the code the failure carries itself, shown: the one its line shows."""
    kind: str
    code: str | None = None
    detail: str | None = ""
    step: str | None = None
    exit: int = 0
    counts: bool = True
    logged: bool = False
    halts: bool = False
    error: BaseException | None = None
    own: str | None = None
    shown: str | None = None


def ending_of(error: BaseException, *, step: str | None = None, exit: int | None = None, counts: bool = True) -> Ending:
    """How error ended, exit_line's line read from it: exit the caller's, else 70, 128 + the signal, or the code's class."""
    kind = outcome_of(error)
    if kind == BUG_CODE:
        return Ending(kind, BUG_CODE, f"{type(error).__name__}: {error}", step, exit or exit_of(BUG_CODE), counts, error=error)
    if kind == INTERRUPTED:
        signum = getattr(error, "signum", signal.SIGINT)
        return Ending(kind, INTERRUPTED, f"stopped by {signal.Signals(signum).name}", step, exit or exit_of(INTERRUPTED, signum), counts,
                      error=error, shown=INTERRUPTED)
    if isinstance(error, subprocess.CalledProcessError):
        command = error.cmd if isinstance(error.cmd, str) else " ".join(map(str, error.cmd))
        return Ending(kind, SUBPROCESS_FAILED, f"{command[:300]} exited {error.returncode}", step, exit or exit_of(SUBPROCESS_FAILED), counts,
                      shown=SUBPROCESS_FAILED)
    said, detail = coded_parts(str(error))
    own = code_of(error)
    # a code the failure carries apart from its words is its code; the words stay whole
    if own and own != said:
        said, detail = None, str(error)
    code = own or said
    return Ending(kind, code, detail, step, exit or getattr(error, "exit", None) or exit_of(code), counts, isinstance(error, Halt), own=own,
                  shown=said)


def precedence(endings) -> Ending:
    """The first interrupt, else the first bug, else the first failure that counts, else ok."""
    for wins in (lambda e: e.kind == INTERRUPTED, lambda e: e.kind == BUG_CODE, lambda e: e.kind == FAILED and e.counts):
        found = next((e for e in endings if wins(e)), None)
        if found is not None:
            return found
    return Ending(OK, logged=True)
