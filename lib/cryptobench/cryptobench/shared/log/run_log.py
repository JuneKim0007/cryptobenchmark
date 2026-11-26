"""The run.log view: one text line per log record, `<UTC time> [<level>] <code>: <subject>: <detail>`, every level."""
from __future__ import annotations

from cryptobench.shared.paths import TEXT_LOG
from .crypto_log import file_text
from .event import BUG, ERROR, LOG, Event


def run_line(e: Event) -> str | None:
    if e.event not in (LOG, ERROR, BUG):
        return None
    return f"{e.ts} [{e.outcome}] {file_text(e.data.get('code'), e.item, e.detail)}"


RUN_VIEW = (TEXT_LOG, run_line)
