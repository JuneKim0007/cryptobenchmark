"""What library code calls: emit() one event; step() a timed step with its counts and the files it wrote."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from pathlib import Path

from .event import END, START
from .tiers import TIER_ATTR
from cryptobench.shared.digest.tree import file_digest

EVENT_ATTR = "cryptobench_event"
# a record crypto_log made: the tty renders it, though it carries an event
LINE_ATTR = "cryptobench_line"
# a record already printed (a data line, or a handler on a root above the library logger): the tty skips it
SHOWN_ATTR = "cryptobench_shown"
LOGGER = logging.getLogger("cryptobench.event")


def emit(stage: str, step: str, event: str, *, kind: str = "static", item: str | None = None, app: str | None = None,
         outcome: str | None = None, durationMs: int | None = None, tokens: dict | None = None,
         costUsd: float | None = None, ref: str | None = None, detail: str = "", data: dict | None = None,
         level: int = logging.INFO, line: str | None = None, tier: str | None = None, shown: bool = False) -> None:
    """tier: tiers.TIER_ATTR on the record (none: a structured event, stored); shown: the tty already printed it."""
    fields = {"stage": stage, "step": step, "event": event, "kind": kind, "item": item, "app": app, "outcome": outcome,
              "durationMs": durationMs, "tokens": tokens, "costUsd": costUsd, "ref": ref, "detail": detail,
              "data": dict(data or {})}
    extra = {EVENT_ATTR: fields, **({LINE_ATTR: True} if line is not None else {}), **({TIER_ATTR: tier} if tier else {}),
             **({SHOWN_ATTR: True} if shown else {})}
    LOGGER.log(level, line if line is not None else detail or f"{stage} {step} {event}", extra=extra)


def elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


class Step:
    def __init__(self):
        self.outcome, self.detail, self.counts, self.files = "ok", "", {}, {}

    def count(self, **counts) -> None:
        self.counts.update(counts)

    def wrote(self, *paths: Path) -> None:
        self.files.update({str(p): file_digest(p) for p in paths})

    def data(self) -> dict:
        return {**({"counts": self.counts} if self.counts else {}), **({"files": self.files} if self.files else {})}


@contextmanager
def step(stage: str, name: str, *, kind: str = "static", item: str | None = None, app: str | None = None,
         detail: str = "", data: dict | None = None):
    s = Step()
    emit(stage, name, START, kind=kind, item=item, app=app, detail=detail, data=data)
    started = time.monotonic()
    try:
        yield s
    except BaseException as e:
        # a terminated failure already has its status line; its end only records it
        reported = {"code": e.code, "reported": True} if getattr(e, "reported", False) else {}
        emit(stage, name, END, kind=kind, item=item, app=app, outcome="failed", durationMs=elapsed_ms(started),
             detail=f"{type(e).__name__}: {e}", data={**s.data(), **reported})
        raise
    emit(stage, name, END, kind=kind, item=item, app=app, outcome=s.outcome, durationMs=elapsed_ms(started),
         detail=s.detail, data=s.data())
