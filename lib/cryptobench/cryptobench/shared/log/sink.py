"""EventSink: every stored log record under a command's root logger (tiers.STORED, whatever its level) as one Event line in events.jsonl, then the
line crypto.log and each view render."""
from __future__ import annotations

import dataclasses
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from cryptobench.shared.document.append import append_line
from cryptobench.shared.paths import UNIT_CRYPTO_LOG, EVENTS, RunTree
from .emit import EVENT_ATTR
from .event import FINDING, LOG, Event
from .levels import CRYPTO_WARN, name_of
from .text_log import text_line
from .stdout import tty_line
from .tiers import CORE, STORED, TIER_ATTR
from .tty import TTY, write_line

# records logged before the device folder is known; a command that never names one drops them
BUFFER_LIMIT = 10000
EXTRA_KEYS = ("code", "input", "source")
# (file under the device folder, the line one event renders to there, or None)
Views = tuple[tuple[str, Callable[[Event], str | None]], ...]


def timestamp(created: float) -> str:
    return datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def to_event(record: logging.LogRecord, run: str) -> Event:
    fields = getattr(record, EVENT_ATTR, None)
    if fields is not None:
        return Event(timestamp(record.created), run, **fields)
    parts = record.name.split(".")
    stage = parts[1] if len(parts) > 1 else parts[0]
    return Event(timestamp(record.created), run, stage, ".".join(parts[2:]) or stage, LOG,
                 outcome=name_of(record.levelno), detail=record.getMessage(),
                 data={k: getattr(record, k) for k in EXTRA_KEYS if hasattr(record, k)})


class EventSink(logging.Handler):

    def __init__(self, views: Views):
        super().__init__(logging.DEBUG)
        self.addFilter(lambda record: getattr(record, TIER_ATTR, CORE) in STORED)
        self.views = views
        self.folder: Path | None = None
        self.run: str | None = None
        self.buffer: list[Event] = []
        self.dropped, self.failed = 0, False
        # the text log's file, relative to the folder or a joined parent's absolute path; None: none (attach decides per run)
        self.text = UNIT_CRYPTO_LOG

    def open(self, run: str) -> None:
        self.folder, self.run, self.buffer, self.dropped, self.failed = None, run, [], 0, False

    def close(self) -> None:
        self.folder, self.run, self.buffer, self.dropped, self.failed = None, None, [], 0, False

    def bind(self, folder: Path) -> None:
        folder = Path(folder)
        # a folder that does not exist is an error the command reports; the log never creates it
        if self.run is None or self.failed or folder == self.folder or not folder.is_dir():
            return
        self.folder = folder
        pending, self.buffer = self.buffer, []
        for event in pending:
            self._write(event)
        if self.dropped:
            self._notice("log_dropped", f"{self.dropped} records logged before the device folder was known were "
                                        f"dropped past the first {BUFFER_LIMIT}", {"dropped": self.dropped})
            self.dropped = 0

    def path(self, name: str) -> Path | None:
        return None if self.folder is None else self.folder / name

    def emit(self, record: logging.LogRecord) -> None:
        if self.failed:
            TTY.last_copy(record)
        if self.run is None or self.failed:
            return
        try:
            event = to_event(record, self.run)
            if self.folder is None:
                if len(self.buffer) < BUFFER_LIMIT:
                    self.buffer.append(event)
                else:
                    self.dropped += 1
                return
            self._write(event)
        except Exception:
            self.handleError(record)

    def _relative(self, value: str | None) -> str | None:
        prefix = f"{self.folder}/"
        return value[len(prefix):] if isinstance(value, str) and value.startswith(prefix) else value

    def noted(self, code: str, detail: str) -> None:
        """A notice into the files only: the terminal's last line stays the failure line."""
        self._write(Event(timestamp(time.time()), self.run, "run", "log", LOG, outcome="notice", detail=f"{code}: {detail}", data={"code": code}))

    def _notice(self, code: str, detail: str, data: dict) -> None:
        """A warning the sink itself writes, a finding like terminate's; through logging it would re-enter the sink."""
        self._write(Event(timestamp(time.time()), self.run, "run", "log", FINDING, outcome="warn", detail=detail,
                          data={**data, "code": code, "action": "warn"}))

    def made(self, folder: Path) -> bool:
        """A folder the log makes for itself (the early-failure folder): its mkdir failing is log_unwritable as a write is."""
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            return True
        except OSError as e:
            self._unwritable(Path(folder), e)
            return False

    def _append(self, path: Path, line: str) -> bool:
        """A file the log cannot write never stops the run: one coded line on stderr, then this target writes nothing more for the run."""
        try:
            return append_line(path, line)
        except OSError as e:
            self._unwritable(path, e)
            return False

    def _unwritable(self, path: Path, error: OSError) -> None:
        if not self.failed:
            write_line(sys.stderr, tty_line(CRYPTO_WARN, f"log_unwritable: {path}: {error.strerror or error}; the run goes on without its log files"))
        self.folder, self.buffer, self.failed = None, [], True

    def _write(self, event: Event) -> None:
        # a target the run dropped, or one not bound yet, writes nothing; every write comes through here
        if self.failed or self.folder is None:
            return
        data = event.data if isinstance(event.data, dict) else {"data": event.data}
        if isinstance(data.get("files"), dict):
            data = {**data, "files": {self._relative(p): d for p, d in data["files"].items()}}
        event = dataclasses.replace(event, ref=self._relative(event.ref), data=data)
        # default=str: a value of a shape no writer planned is written as text, never lost with its event
        cut = [EVENTS] if self._append(RunTree(self.folder).log.events, json.dumps(event.to_json(), default=str)) else []
        for name, view in (((self.text, text_line),) if self.text else ()) + tuple(self.views):
            line = None if self.failed else view(event)
            if line is not None and self._append(self.folder / name, line):
                cut.append(name)
        for name in [] if self.failed else cut:
            self._notice("append_repaired", f"{name} ended mid-line; a newline went before the next line", {"file": name})
