"""attach(): the targets a command installs under its root logger, the tty and the event sink with crypto.log; command_run(): one command's run events."""
from __future__ import annotations

import logging
import os
import secrets
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from cryptobench.shared.paths import BUG_LOG, CRYPTO_LOG
from .emit import LOGGER, elapsed_ms, emit
from .event import RUN_END, RUN_START
from .sink import EventSink, Views
from .tty import TTY

# the root a runner process attaches: the library's logger is below it
LIBRARY_ROOT = "cryptobench"
# a child that names this joins its parent's run: the parent's device folder may be the child's run folder
RUN_ENV = "CRYPTOBENCH_LOG_RUN"
SINK = EventSink(())
_root: str | None = None
_depth, _opened, _joined = 0, time.monotonic(), False


def _run_id() -> str:
    return f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"


def _sink(root: str, views: Views) -> None:
    # one sink per process; another root or views replaces it
    global SINK, _root
    if (root, views) == (_root, SINK.views):
        return
    for logger in ([logging.getLogger(_root)] if _root is not None else []) + [LOGGER]:
        logger.removeHandler(SINK)
    SINK, _root = EventSink(views), root


def attach(root: str, views: Views, device_results: Path | None = None) -> None:
    """At a command's start with no folder: the targets on the root logger, a new run (or the parent's, RUN_ENV); again once the folder is known:
    events.jsonl and crypto.log."""
    _sink(root, views)
    logger = logging.getLogger(root)
    under = LOGGER.name.startswith(f"{root}.")
    if TTY not in logger.handlers:
        logger.addHandler(TTY)
    # the root's own records and the library's events (which a root above them already receives); the sink takes every level, so every
    # logger on the way passes it
    for target in (logger,) if under else (logger, LOGGER):
        if SINK not in target.handlers:
            target.addHandler(SINK)
    for target in (logger, LOGGER):
        target.setLevel(logging.DEBUG)
    # a command another command calls in-process joins the caller's run
    global _opened, _joined
    if _depth == 0 and device_results is None:
        _opened, parent = time.monotonic(), os.environ.get(RUN_ENV)
        _joined = bool(parent)
        SINK.open(parent or _run_id())
        command = _command()
        if not _joined:
            emit("run", command, RUN_START, detail=" ".join([command, *sys.argv[1:]]))
    if device_results is not None:
        SINK.bind(Path(device_results))


def bind(folder: Path) -> None:
    """The run's folder once it is known: the buffered records are written there; without an attached run, nothing."""
    SINK.bind(Path(folder))


def nested() -> bool:
    """Inside command_run, whether another command's run encloses this one: a command it calls in-process."""
    return _depth > 1


def open_here(folder: Path) -> bool:
    """Whether the folder's crypto.log is the run this process logs into (its own or the parent's it joined), so it is still being written."""
    path = Path(folder) / CRYPTO_LOG
    if SINK.run is None or not path.is_file():
        return False
    with path.open(encoding="utf-8", errors="replace") as f:
        marks = {tuple(line.split()[2:5]) for line in f}
    return ("run", SINK.run, "started:") in marks and ("run", SINK.run, "ended:") not in marks


def current_run() -> str | None:
    return SINK.run


def run_id() -> str:
    """The attached run's id; a call outside any command run gets one of its own."""
    return SINK.run or _run_id()


def bug_log() -> Path | None:
    return SINK.path(BUG_LOG)


def _command() -> str:
    path = Path(sys.argv[0])
    parts = path.parts
    if _root in parts and path.stem == "__main__":
        return ".".join(parts[len(parts) - parts[::-1].index(_root):-1]) or _root
    return path.stem or _root or ""


class Run:
    outcome = "failed"


@contextmanager
def command_run():
    """The outermost command of a process emits run_end, then lets the folder go; attach() emitted its run_start."""
    global _depth
    outer, run = _depth == 0, Run()
    _depth += 1
    try:
        yield run
    except KeyboardInterrupt:
        run.outcome = "interrupted"
        raise
    finally:
        _depth -= 1
        if outer:
            if not _joined:
                emit("run", _command(), RUN_END, outcome=run.outcome, durationMs=elapsed_ms(_opened))
            SINK.close()
