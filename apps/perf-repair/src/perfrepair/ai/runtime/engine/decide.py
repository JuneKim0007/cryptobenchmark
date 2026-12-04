"""decide(): a DecisionKind (classify, grouping assign) through OutboxLoop: gates, ask, the checked state's files each turn; every
attempt goes to log/ai/<kind>.yaml, as Job's do."""
from __future__ import annotations

import time
from pathlib import Path

from ....dto.decision import OutboxRecord
from ....dto.prompt import Charter
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.log.emit import elapsed_ms
from ....validation.failed import require
from ...log.attempt_log import AttemptLog
from ...log.where import Where
from ...model.tier import Tier
from ..agent import Conversations
from .ask import Asked, Limits, ask
from .events import cost, tokens
from .kind import DecisionKind
from .loop import ItemEnd, OutboxLoop
from .outbox import Outbox, activate
from cryptobench.shared.log.crypto_log import INFO_LINE

NO_TIER = Tier("none")


class _Decided:
    """A DecisionKind as OutboxLoop's kind: the kind's own methods, and how decide asks, logs and checkpoints."""

    def __init__(self, kind: DecisionKind, charter: Charter, conversations: Conversations, limits: Limits, log: AttemptLog,
                 outbox: Outbox, replaced: Outbox | None):
        self.kind, self.charter, self.conversations, self.limits, self.log = kind, charter, conversations, limits, log
        self.outbox, self.replaced, self.tier = outbox, replaced, getattr(conversations, "tier", NO_TIER)

    def __getattr__(self, name):
        return getattr(self.kind, name)

    def settle(self, item, state, seq: int) -> ItemEnd:
        kind = self.kind
        require(f"{kind.name} item {item.key}", kind.admit(item) if hasattr(kind, "admit") else [])
        asked_at = time.monotonic()
        asked = ask(self.conversations, self.charter, kind.render(item, state), lambda text: kind.check(item, text, state), self.limits,
                    narrow=(lambda: kind.narrowed(item, state)) if hasattr(kind, "narrowed") else None)
        accepted = asked.decision is not None
        record = OutboxRecord(seq, item.key, "decided" if accepted else "dropped", asked.last.session, asked.last.turn, asked.decision,
                              () if accepted else tuple(asked.problems), self.tier.to_json(), asked.answered)
        return ItemEnd(record, self._entry(item, asked, record, elapsed_ms(asked_at)))

    def _entry(self, item, asked: Asked, record: OutboxRecord, took: int) -> dict:
        return {"item": item.key, "label": self.kind.label(item), "attempt": 1, "tier": self.tier.to_json(), "answered": asked.answered,
                "outcome": record.outcome, "durationMs": took, "tokens": tokens(asked.turns), "costUsd": cost(asked.turns),
                "turns": [{"session": t.session, "turn": t.turn, "status": t.status, "problems": list(t.problems),
                           "text": (t.reply or {}).get("text"), "promptTokens": t.promptTokens} for t in asked.turns],
                **({"narrowedFrom": asked.narrowedFrom} if asked.narrowedFrom else {}),
                **({"reason": {"source": "no_submit", "problems": list(record.problems)}} if record.problems else {})}

    def started(self, records: list, pending: list, limit: int | None) -> tuple[str | None, dict]:
        outcome = "rotated" if self.replaced is not None else ("resumed" if records else "opened")
        return outcome, {"outbox": self.outbox.fingerprint, "replaced": self.replaced and self.replaced.fingerprint, "committed": len(records),
                         "pending": len(pending) if limit is None else min(len(pending), limit), "tier": str(self.tier)}

    def ended(self, records: list, pending: list, asked: int, counts: dict) -> dict:
        return {"counts": {**counts, "committed": len(records), "left": len(pending) - asked}, "outbox": self.outbox.fingerprint}

    def replayed(self, state, records: list[OutboxRecord]) -> None:
        # a bad outbox is refused before anything is asked; each decision after is validated by the loop
        require(self.kind.name, self.kind.validate(state, records))

    def checkpoint(self, state, records: list[OutboxRecord]) -> None:
        for file, document in self.kind.documents(state, records).items():
            write_json(file, document)

    def logged(self, entry: dict) -> None:
        self.log.append(entry)


def decide(kind: DecisionKind, charter: Charter, conversations: Conversations, root: Path, limits: Limits = Limits(),
           limit: int | None = None, echo=INFO_LINE, where: Where | None = None, device: Path | None = None):
    """device: where log/ai/<kind>.yaml lives; the kind's own folder when none is given."""
    root, where = Path(root), where or Where(kind.name, "decide")
    log = AttemptLog(device or root, kind.name, where, echo).open()
    outbox, replaced = activate(root, charter)
    records = outbox.records()
    if replaced is not None:
        echo(f"charter changed: outbox {replaced.fingerprint} → {outbox.fingerprint} "
             f"({len(replaced.records())} records kept in {replaced.fingerprint}, {len(records)} resumed)")
    return OutboxLoop(_Decided(kind, charter, conversations, limits, log, outbox, replaced), outbox, records, where).run(limit).state
