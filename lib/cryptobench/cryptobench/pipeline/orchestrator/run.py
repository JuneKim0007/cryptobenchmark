"""pipeline.py --session: the plan, then order groups in ascending order, one worker per target and suite (sequential until parallel lands); a
skip or failure ends only its own run and is logged in the session's crypto.log, the target log and the summary; a stop reaches the running worker."""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from typing import Callable

from cryptobench.pipeline.orchestrator import index
from cryptobench.pipeline.orchestrator import plan as session_plan
from cryptobench.pipeline.orchestrator import suite_config
from cryptobench.pipeline.orchestrator.board import StatusBoard
from cryptobench.pipeline.orchestrator.summary import Row, table, written
from cryptobench.pipeline.orchestrator.worker import COMPLETE, SERIAL, Worker
from cryptobench.shared import paths
from cryptobench.shared.device import attached
from cryptobench.shared.document.append import append_line
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.log.attach import bind
from cryptobench.shared.log.crypto_log import INFO_LINE, process_log
from cryptobench.shared.log.levels import CRYPTO_INFO
from cryptobench.shared.log.sink import timestamp
from cryptobench.shared.log.stdout import label
from cryptobench.shared.log.tty import answer
from cryptobench.shared.process.lock import DeviceLock
from cryptobench.pipeline.orchestrator import targets as session_targets
from cryptobench.pipeline.orchestrator.session_file import HOST
from cryptobench.pipeline.orchestrator.targets import TargetSpec
from cryptobench.shared.process import stop as process_stop

POLL_SECONDS = 1.0
UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def folder_name(target: str) -> str:
    """A target name as a folder name on every host: emulator:cb-api33 -> emulator-cb-api33."""
    return UNSAFE.sub("-", target)


def pipeline_command(target: TargetSpec, config: Path, results: Path, passed: list[str]) -> list[str]:
    mode = "--bench" if target.kind == HOST else "--device"
    return [sys.executable, str(paths.repo().root / paths.PIPELINE), "--config", str(config), "--results", str(results), "--per-suite", mode, *passed]


def session_options(session) -> list[str]:
    """The session keys every worker gets; an unwritten key leaves the worker's own default."""
    return (["--discovery", session.discovery] if session.discovery else []) + \
        (["--probe-store", str(session.probe_store)] if session.probe_store else [])


class Session:
    """The session's records, in its folder's crypto.log with the target and suite as their context; a target's line also joins its target log."""

    def __init__(self, folder: Path, name: str):
        self.folder, self.name = folder, name

    def log(self, line: str, target: str | None = None, suite: str | None = None, *, subject: bool = True) -> None:
        """A coded line that goes on; subject: the target and suite are its subject, else only its target log names them."""
        process_log.derive(**({"target": target, "suite": suite} if subject else {})).coded(line)
        if target is not None:
            self.to_target(target, suite, line)

    def to_target(self, target: str, suite: str | None, text: str) -> None:
        append_line(self.target_log(target, suite), f"{timestamp(time.time())} session: {text}")

    def target_log(self, target: str, suite: str | None) -> Path:
        return self.folder / folder_name(target) / f"{suite or 'target'}.log"

    def config(self, target: str, suite: str) -> Path:
        return self.folder / folder_name(target) / f"{suite}.global.yaml"


def run_session(session_file: Path, results: Path, config: Callable[[], Path], passed: list[str],
                command: Callable[[TargetSpec, Path, Path, list[str]], list[str]] = pipeline_command, board: StatusBoard | None = None) -> list[Row]:
    """passed: the run options every worker gets; command builds a worker's argv (tests pass fake workers)."""
    session, rows, known, resolved = session_plan.resolved(session_file, config)
    for line in attached.listing(rows, known) + session_plan.lines(session, resolved, results):
        INFO_LINE(line)
    folder = paths.Results(results).session(session.name)
    passed = passed + session_options(session)
    with DeviceLock.take(folder):
        bind(folder)
        return orchestrated(session, resolved, Session(folder, session.name), results, passed, command, board or StatusBoard())


def orchestrated(session, resolved, log: Session, results, passed, command, board) -> list[Row]:
    log.log(f"session_started: {session.name}: {session.path}")
    if SERIAL in os.environ:
        log.log(f"android_serial_ignored: {SERIAL} is set; each device target gets its own serial")
    for line in session_plan.notices(resolved):
        log.log(line)
    for name, line in session_plan.suppressions(resolved):
        log.log(line, name, subject=False)
    summary = []
    for name, line in resolved.skipped:
        process_log.crypto_log(CRYPTO_INFO, None, session_plan.skip_line(name, line))
        log.to_target(name, None, f"skipped: {line}")
        summary.append(Row(name, "-", "skipped", line.split(":", 1)[0]))
    stop = session_targets.nothing_to_measure(resolved)
    if stop:
        finish(log, summary)
        raise stop
    pending, current = [(target, suite) for group in session_targets.groups(resolved.targets) for target in group for suite in target.suites], None
    try:
        while pending:
            current = pending.pop(0)
            row, interrupt = ran(*current, log, results, passed, command, board)
            summary.append(row)
            current = None
            if interrupt is not None:
                raise interrupt
    except BaseException:
        # the summary is written once, on every way out: the worker a session error stopped, then those never started
        summary += [Row(current[0].name, current[1].stem, "stopped")] if current is not None else []
        summary += [Row(t.name, s.stem, "not started") for t, s in pending]
        finish(log, summary, board)
        raise
    finish(log, summary, board)
    unfinished = [row for row in summary if row.state not in COMPLETE]
    if unfinished:
        raise CommandError(f"session_incomplete: {len(unfinished)} of {len(summary)} rows did not finish; "
                           f"see {log.folder / paths.SESSION_SUMMARY}")
    return summary


def ran(target: TargetSpec, suite: Path, log: Session, results: Path, passed, command, board) -> tuple[Row, KeyboardInterrupt | None]:
    """One suite on one target; its config generated, its worker started, watched and its outcome logged; the interrupt that stopped it, or
    None. Any other error stops the worker too, then goes on."""
    config = suite_config.written(target.config, suite, log.config(target.name, suite.stem))
    worker = Worker(command(target, config, results, passed), target.transport, target.kind, log.target_log(target.name, suite.stem))
    log.log(f"worker_started: {' '.join(worker.command)}", target.name, suite.stem)
    worker.start()
    interrupt = None
    try:
        while worker.poll() is None:
            board.update(target.name, f"{suite.stem}: {worker.last_line() or 'started'}")
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt as stopped:
        worker.stop(process_stop.PIPELINE_GRACE_SECONDS, POLL_SECONDS)
        interrupt = stopped
    except BaseException:
        worker.stop(process_stop.PIPELINE_GRACE_SECONDS, POLL_SECONDS)
        raise
    outcome = worker.outcome()
    status = outcome.state if outcome.line is None else f"{outcome.state}: {outcome.line}"
    board.update(target.name, f"{suite.stem}: {status}")
    log.log(f"worker_ended: {outcome.state}: {outcome.line or outcome.results or ''}".rstrip(": "), target.name, suite.stem)
    return Row(target.name, suite.stem, outcome.state, outcome.code, outcome.results), interrupt


def finish(log: Session, summary: list[Row], board: StatusBoard | None = None) -> None:
    if board:
        board.done()
    path = written(summary, log.folder / paths.SESSION_SUMMARY)
    process_log.data(label("summary"), path)
    for row in table(summary):
        answer(f"  {row}")
    process_log.data(label("index"), index.written(log.name, summary, log.folder / paths.INDEX))
