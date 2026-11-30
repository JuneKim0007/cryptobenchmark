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

from cryptobench.shared.errors.glossary import EXITS, USAGE
from cryptobench.shared.paths import BUG_LOG, UNIT_CRYPTO_LOG, KEPT_CRYPTO_LOG, user_logs
from .emit import LOGGER, elapsed_ms, emit
from .crypto_log import process_log
from .event import RUN_END, RUN_START
from .levels import CRYPTO_DEBUG
from .sink import EventSink, Views
from .tty import TTY

USAGE_EXIT = EXITS[USAGE]
# the root a runner process attaches: the library's logger is below it
LIBRARY_ROOT = "cryptobench"
# `<run id> <parent pid> <parent's text log>`: a child of that live parent joins its run and appends to its text log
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


def attach(root: str, views: Views, device_results: Path | None = None, *, kept: bool = False) -> None:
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
        _opened, value = time.monotonic(), os.environ.get(RUN_ENV)
        parent = _parent(value)
        _joined = parent is not None
        SINK.open(parent[0] if parent else _run_id())
        # one writer per file: a joined child appends to its parent's text log, a command that keeps its folder writes log/crypto.log
        SINK.text = parent[1] if parent else KEPT_CRYPTO_LOG if kept else UNIT_CRYPTO_LOG
        command = _command()
        if not _joined:
            emit("run", command, RUN_START, detail=" ".join([command, *sys.argv[1:]]))
        if value and not parent:
            process_log.crypto_log(CRYPTO_DEBUG, None, f"{RUN_ENV} {value!r} names no live parent of this process; a run of its own")
    if device_results is not None:
        SINK.bind(Path(device_results))


def _parent(value: str | None) -> tuple[str, str | None] | None:
    """(run id, text log path or None) from RUN_ENV when it names this process's parent and that parent is alive; else None."""
    run, pid, path = ((value or "").split(" ", 2) + ["", "", ""])[:3]
    if not run or not pid.isdigit() or int(pid) != os.getppid():
        return None
    try:
        os.kill(int(pid), 0)
    except OSError:
        return None
    return run, path or None


def joining_env() -> dict[str, str]:
    """RUN_ENV for a child that joins this run: its id, this pid and this run's text log once a folder is bound."""
    text = SINK.path(SINK.text) if SINK.text else None
    return {RUN_ENV: f"{run_id()} {os.getpid()} {text or ''}"}


def bind(folder: Path) -> None:
    """The run's folder once it is known: the buffered records are written there; without an attached run, nothing."""
    SINK.bind(Path(folder))


def nested() -> bool:
    """Inside command_run, whether another command's run encloses this one: a command it calls in-process."""
    return _depth > 1


def current_run() -> str | None:
    return SINK.run


def run_id() -> str:
    """The attached run's id; a call outside any command run gets one of its own."""
    return SINK.run or _run_id()


def bug_log() -> Path | None:
    """The bound folder's bug.log, when this command's views keep one."""
    return SINK.path(BUG_LOG) if any(name == BUG_LOG for name, _ in SINK.views) else None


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
    """The outermost command of a process emits run_end, then lets the folder go; attach() emitted its run_start. A failed run that named no
    folder keeps its log in user_logs()/<run id>/ (a joined child <run id>-<pid>/), a usage refusal aside."""
    global _depth
    outer, run, usage = _depth == 0, Run(), False
    _depth += 1
    try:
        yield run
    except KeyboardInterrupt:
        run.outcome = "interrupted"
        raise
    except SystemExit as stop:
        # the outcome is the real exit's: 0 (a help, all_cases_skipped) is ok; a usage refusal keeps no log either
        usage = stop.code == USAGE_EXIT
        if stop.code in (0, None):
            run.outcome = "ok"
        raise
    finally:
        _depth -= 1
        if outer:
            if run.outcome != "ok" and not usage and SINK.run is not None and SINK.folder is None and not SINK.failed:
                _early_log()
            if not _joined:
                emit("run", _command(), RUN_END, outcome=run.outcome, durationMs=elapsed_ms(_opened))
            SINK.close()


def _early_log() -> None:
    folder = user_logs() / (f"{SINK.run}-{os.getpid()}" if _joined else SINK.run)
    if not SINK.made(folder):
        return
    SINK.text = UNIT_CRYPTO_LOG
    SINK.bind(folder)
    SINK.noted("early_log", f"no results folder was named; this run's log is in {folder}")
