"""events.jsonl read whole, or followed: only whole lines, so a line being written is read on the next poll; a line a
crash cut short is skipped."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptobench.shared.document.document import REFUSED
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.event import Event
from cryptobench.shared.document.optional import optional


@dataclass(frozen=True)
class Jsonl:
    """records: (line number, value) of each whole line; cut: lines a crash cut short, skipped; bad: (line, error) of
    the others that do not parse; partial: the last line has no newline yet."""
    records: list[tuple[int, Any]]
    cut: list[int]
    bad: list[tuple[int, str]]
    partial: bool


CUT = object()


def jsonl_value(line: str) -> Any:
    """The line's value; CUT for a prefix of a JSON value, which a crash leaves: it fails only at its end, or in a string
    left open, which a whole written line never has; else ValueError."""
    try:
        return json.loads(line)
    except json.JSONDecodeError as e:
        at_end = e.pos >= len(line.rstrip()) or e.msg.startswith("Unterminated string")
        if line.lstrip().startswith(("{", "[")) and at_end:
            return CUT
        raise


def read_jsonl(path: Path) -> Jsonl:
    text = optional(path, Path.read_text, "")
    records, cut, bad = [], [], []
    for n, line in enumerate(text[:text.rfind("\n") + 1].splitlines(), 1):
        try:
            value = jsonl_value(line)
        except ValueError as e:
            bad.append((n, str(e)))
            continue
        (cut.append(n) if value is CUT else records.append((n, value)))
    return Jsonl(records, cut, bad, bool(text) and not text.endswith("\n"))


def event_time(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _event(value, number: int) -> Event:
    try:
        return Event.from_json(value)
    except (TypeError, ValueError) as e:
        raise InputError(f"events_unreadable: line {number}: {e}") from None


def parse(line: str, number: int) -> Event | None:
    try:
        value = jsonl_value(line)
    except ValueError as e:
        raise InputError(f"events_unreadable: line {number}: {e}") from None
    return None if value is CUT else _event(value, number)


def read_events(path: Path, missing=REFUSED) -> list[Event]:
    if missing is not REFUSED and not Path(path).is_file():
        return missing
    found = read_jsonl(path)
    if found.bad:
        number, error = found.bad[0]
        raise InputError(f"events_unreadable: line {number}: {error}")
    return [_event(value, n) for n, value in found.records]


class Follower:
    """New whole lines since the last poll; a file that shrank was replaced and is read again from its start."""

    def __init__(self, path: Path, from_start: bool):
        self.path, self.offset, self.line = Path(path), 0, 0
        if not from_start and self.path.is_file():
            self.offset = self.path.stat().st_size
            self.line = self.path.read_bytes().count(b"\n")

    def poll(self) -> list[Event]:
        if not self.path.is_file():
            return []
        if self.path.stat().st_size < self.offset:
            self.offset, self.line = 0, 0
        with self.path.open("rb") as f:
            f.seek(self.offset)
            chunk = f.read()
        whole = chunk[:chunk.rfind(b"\n") + 1]
        self.offset += len(whole)
        out = []
        for raw in whole.decode().splitlines():
            self.line += 1
            event = parse(raw, self.line)
            if event is not None:
                out.append(event)
        return out
