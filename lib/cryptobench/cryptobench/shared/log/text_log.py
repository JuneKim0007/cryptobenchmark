"""The crypto.log view: one text line per stored log record, `<UTC time> [<level>] <code>: <subject>: <detail>`, between the run's start and end lines;
a finding that goes on (terminate's warn or skip, the sink's own notices) at warn."""
from __future__ import annotations

from .crypto_log import file_text, said_code
from .event import BUG, ERROR, FINDING, LOG, RUN_END, RUN_START, Event
from .levels import CRYPTO_WARN, NAMES
from .stdout import seconds

GOING_ON = ("warn", "skip")


def coded_text(e: Event) -> str:
    """A record's `<code>: <subject>: <detail>`, as crypto.log and the run's problems hold it."""
    return file_text(said_code(e.data.get("code"), e.detail), e.item, e.detail)


def text_line(e: Event) -> str | None:
    if e.event == RUN_START:
        return f"{e.ts} [info] run {e.run} started: {e.detail}"
    if e.event == RUN_END:
        return f"{e.ts} [info] run {e.run} ended: {e.outcome}{f' in {seconds(e.durationMs)}' if e.durationMs is not None else ''}"
    if e.event == FINDING and e.data.get("action") in GOING_ON:
        return f"{e.ts} [{NAMES[CRYPTO_WARN]}] {coded_text(e)}" + (f"; next: {e.data['next']}" if e.data.get("next") else "")
    if e.event not in (LOG, ERROR, BUG):
        return None
    return f"{e.ts} [{e.outcome}] {coded_text(e)}"
