"""The crypto.log view: one text line per log record, `<UTC time> [<level>] <code>: <subject>: <detail>`, every level, between the run's start
and end lines."""
from __future__ import annotations

from cryptobench.shared.paths import CRYPTO_LOG
from .crypto_log import file_text, said_code
from .event import BUG, ERROR, LOG, RUN_END, RUN_START, Event


def _seconds(ms: int | None) -> str:
    return "" if ms is None else f" in {ms / 1000:.1f}s"


def text_line(e: Event) -> str | None:
    if e.event == RUN_START:
        return f"{e.ts} [info] run {e.run} started: {e.detail}"
    if e.event == RUN_END:
        return f"{e.ts} [info] run {e.run} ended: {e.outcome}{_seconds(e.durationMs)}"
    if e.event not in (LOG, ERROR, BUG):
        return None
    return f"{e.ts} [{e.outcome}] {file_text(said_code(e.data.get('code'), e.detail), e.item, e.detail)}"


TEXT_VIEW = (CRYPTO_LOG, text_line)

