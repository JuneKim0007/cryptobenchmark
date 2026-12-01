"""terminate(): where a coded stop, warning or skip is decided: one event, then a Halt or the action to take; a warning or skip is also its line at
warn, as a failure line is error whatever its code."""
from __future__ import annotations

from cryptobench.shared.errors import policy
from cryptobench.shared.errors.glossary import STOP
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.log.event import FINDING
from cryptobench.shared.log.crypto_log import tty_text
from cryptobench.shared.log.emit import emit
from cryptobench.shared.log.levels import CRYPTO_WARN
from cryptobench.shared.log.tiers import tier_of
from .codes import CODES


def decided(code: str) -> str:
    """The action a code takes now: its stops.<code> setting, else its default."""
    return policy.action(CODES[code])


def terminate(code: str, detail: str, *, stage: str, step: str, item: str | None = None, app: str | None = None,
              ref: str | None = None, data: dict | None = None, inner: str | None = None, trace: str = "",
              next_step: str | None = None) -> str:
    """Returns warn or skip; trace: lines the Halt's message carries and the status line leaves out; next_step: what this
    cause calls for, when the code's own next cannot know it."""
    c = CODES[code]
    chosen = decided(code)
    next_step = next_step or c.next
    fields = {**(data or {}), "code": code, "action": chosen, "next": next_step, **({"inner": inner} if inner else {})}
    # a stop's record is the Halt's error line
    said = detail + (f"; next: {next_step}" if next_step else "")
    going_on = {} if chosen == STOP else {"level": CRYPTO_WARN, "line": tty_text(code, item, said), "tier": tier_of(code)}
    emit(stage, step, FINDING, item=item, app=app, outcome=chosen, ref=ref, detail=detail, data=fields, **going_on)
    if chosen == STOP:
        raise Halt(code, detail + trace, next_step, c.exit, inner)
    return chosen


def halt_of(code: str, detail: str, **where) -> Halt:
    """A fixed stop terminated and its Halt handed back, for a caller that records it instead of raising it."""
    if not CODES[code].fixed or CODES[code].action != STOP:
        raise ValueError(f"{code} is not a fixed stop")
    try:
        terminate(code, detail, **where)
    except Halt as h:
        return h
    raise ValueError(f"{code} did not stop")
