"""OutboxLoop: the one item loop over an outbox, for decide's kinds and every Job. Each pending item is settled, applied and validated
before its record is committed; a decision that fails validation on its own is committed as dropped, and its attempt logged once after."""
from __future__ import annotations

import time
from dataclasses import replace
from typing import Any, NamedTuple, Protocol

from cryptobench.shared.log.emit import elapsed_ms, emit
from cryptobench.shared.log.event import END, START
from cryptobench.shared.stop.ending import outcome_of
from ....dto.decision import OutboxRecord
from ....validation.failed import require
from .replay import current, key_of, project

DROPPED = "dropped"


class Ran(NamedTuple):
    state: Any
    asked: int


class ItemEnd(NamedTuple):
    """An item's end as its record and the attempt-log entry of the attempt that made it (None: logged already)."""
    record: OutboxRecord
    entry: dict | None


class OutboxKind(Protocol):
    name: str

    def items(self) -> list: ...

    def empty(self) -> Any: ...

    def apply(self, state, item, record: OutboxRecord) -> None: ...

    def validate(self, state, records: list[OutboxRecord]) -> list[str]: ...

    def settle(self, item, state, seq: int) -> ItemEnd: ...

    def started(self, records: list, pending: list, limit: int | None) -> tuple[str | None, dict]: ...

    def ended(self, records: list, pending: list, asked: int, counts: dict) -> dict: ...

    def replayed(self, state, records: list[OutboxRecord]) -> None: ...

    def checkpoint(self, state, records: list[OutboxRecord]) -> None: ...

    def logged(self, entry: dict) -> None: ...


def _rejected(entry: dict | None, problems: list[str]) -> dict | None:
    return entry and {**entry, "outcome": DROPPED, "reason": {"source": "validation", "problems": list(problems)}}


class OutboxLoop:
    """kind's items over outbox (None: no outbox, nothing kept), where: the events' stage, step and app."""

    def __init__(self, kind: OutboxKind, outbox, records: list[OutboxRecord], where):
        self.kind, self.outbox, self.records, self.where = kind, outbox, list(records), where

    def run(self, limit: int | None = None) -> Ran:
        kind, records, w = self.kind, self.records, self.where
        items, kept = kind.items(), {}
        state = project(kind, records, items)
        for r in records:
            kept.setdefault(r.item, []).append(r)
        # a kind that settles some items in code asks only its pending ones; a record that is not current leaves its item pending
        asking = kind.pending() if hasattr(kind, "pending") else items
        pending = [i for i in asking if not any(current(kind, r, i) for r in kept.get(key_of(kind, i), ()))]
        outcome, data = kind.started(records, pending, limit)
        emit(w.stage, w.step, START, kind="model", app=w.app, outcome=outcome, data=data)
        started, asked, counts, ended = time.monotonic(), 0, {"decided": 0, DROPPED: 0}, "ok"
        try:
            kind.replayed(state, records)
            kind.checkpoint(state, records)
            for item in pending[:limit]:
                state = self._one(item, state)
                counts[records[-1].outcome] += 1
                asked += 1
                kind.checkpoint(state, records)
        except BaseException as e:
            ended = outcome_of(e)
            raise
        finally:
            emit(w.stage, w.step, END, kind="model", app=w.app, outcome=ended, durationMs=elapsed_ms(started),
                 data=kind.ended(records, pending, asked, counts))
        return Ran(state, asked)

    def _one(self, item, state):
        kind, records = self.kind, self.records
        record, entry = kind.settle(item, state, len(records) + 1)
        try:
            kind.apply(state, item, record)
            problems = kind.validate(state, [*records, record])
            if problems:
                state = project(kind, records)
                record, entry = replace(record, outcome=DROPPED, decision=None, problems=tuple(problems)), _rejected(entry, problems)
                kind.apply(state, item, record)
                require(kind.name, kind.validate(state, [*records, record]))
            if self.outbox is not None:
                committed = self.outbox.append(record)
                require(f"{kind.name} record {record.seq}", [] if committed == record else ["reads back different"])
            records.append(record)
        finally:
            # what the attempt cost is kept, committed or not; an uncommitted item is asked again on a rerun
            if entry is not None:
                kind.logged(entry)
        return state
