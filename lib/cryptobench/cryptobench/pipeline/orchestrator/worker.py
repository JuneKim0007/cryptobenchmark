"""Worker: one pipeline.py child for one target's suite, in its own process group with its transcript in the target log; a stopped
session stops the child's whole group (shared/process/stop.py)."""
from __future__ import annotations

import dataclasses
import os
import subprocess
from pathlib import Path

from cryptobench.shared import paths
from cryptobench.shared.device.attached import EMULATOR
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.errors.coded import code_in
from cryptobench.shared.errors.failures import ALL_CASES_SKIPPED
from cryptobench.shared.log.stdout import ERROR, RESULTS, last
from cryptobench.shared.results.identity import error_names
from cryptobench.pipeline.orchestrator.session_file import HOST
from cryptobench.shared.process.env import child_env
from cryptobench.shared.process.stop import stop as stop_group
from cryptobench.shared.stop.interrupt import STOP_SIGNALS
from cryptobench.shared.stop.exit_line import signal_name
from cryptobench.shared.document.optional import optional

SERIAL = "ANDROID_SERIAL"


FINISHED, ALL_SKIPPED = "finished", "all_skipped"
# a row whose worker ran to its end
COMPLETE = (FINISHED, ALL_SKIPPED)


@dataclasses.dataclass(frozen=True)
class Outcome:
    state: str
    # the worker's last coded line, None when it finished; all_skipped: the manifest's all_cases_skipped line
    line: str | None
    results: str | None

    @property
    def code(self) -> str | None:
        return code_in(self.line) if self.line else None


SUPPRESS = "CRYPTOBENCH_SUPPRESS_ERRORS"
# a host run refuses --suppress-errors, which SUPPRESS sets
DEVICE_ONLY = (SERIAL, SUPPRESS)
# androidx.benchmark's error an emulator raises
EMULATOR_ERROR = "EMULATOR"


def suppressed(given: str, kind: str) -> str:
    """The session's --suppress-errors for one device target: EMULATOR on an emulator, never on any other kind; the other names kept."""
    names = [name for name in error_names(given) if name != EMULATOR_ERROR] + ([EMULATOR_ERROR] if kind == EMULATOR else [])
    return ",".join(names)


def suppression_notice(name: str, kind: str) -> str | None:
    """The notice when a device target's kind changed what the session gave; None on the host or when the set is the same."""
    if kind == HOST:
        return None
    given = os.environ.get(SUPPRESS, "")
    chosen = suppressed(given, kind)
    if error_names(chosen) == error_names(given):
        return None
    return f"suppress_errors_by_kind: {name}: {kind} target gets suppressErrors {chosen or 'none'} (session gave {given or 'none'})"


def environment(serial: str | None, kind: str) -> dict[str, str]:
    """The orchestrator's environment with ANDROID_SERIAL set to the target's serial and suppressErrors by its kind; on the host without the
    device-only variables; every level logged, since the target log keeps the worker's output."""
    kept = child_env(withheld=DEVICE_ONLY, captured=True)
    return kept if kind == HOST else {**kept, SERIAL: serial, SUPPRESS: suppressed(os.environ.get(SUPPRESS, ""), kind)}


class Worker:

    def __init__(self, command: list[str], serial: str | None, kind: str, log: Path):
        self.command, self.serial, self.kind, self.log = command, serial, kind, log
        self.process: subprocess.Popen | None = None
        self.stopped = False

    def start(self) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a") as out:
            self.process = subprocess.Popen(self.command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                            env=environment(self.serial, self.kind), start_new_session=True)

    def poll(self) -> int | None:
        return self.process.poll()

    def last_line(self) -> str:
        lines = [line for line in self.transcript() if line.strip()]
        return lines[-1] if lines else ""

    def transcript(self) -> list[str]:
        return optional(self.log, lambda log: log.read_text(errors="replace").splitlines(), [])

    def stop(self, grace: float, poll: float) -> None:
        """pipeline.py stops as on Ctrl-C and writes its partial manifest; past the grace, or on a second Ctrl-C, the group is killed."""
        self.stopped = True
        stop_group(self.process, grace, poll)

    def outcome(self) -> Outcome:
        lines = self.transcript()
        error = last(ERROR, lines)
        code = self.process.returncode
        state = "stopped" if self.stopped else FINISHED if code == 0 else "failed"
        line = error if error is not None else None if code == 0 else f"subprocess_failed: pipeline.py {ended(code)}"
        results = last(RESULTS, lines)
        skipped = all_skipped(results) if state == FINISHED and results else None
        if skipped:
            return Outcome(ALL_SKIPPED, skipped, results)
        return Outcome(state, line if state != FINISHED else None, results)


def ended(code: int) -> str:
    """How a worker that printed no error line ended: by a signal (killed, or 128 + a stop signal), else its exit."""
    signum = -code if code < 0 else code - 128 if code - 128 in STOP_SIGNALS else None
    return f"ended by {signal_name(signum)}" if signum else f"exited {code}"


def all_skipped(results: str) -> str | None:
    """The all_cases_skipped line of the run's manifest: every case a coded preparation skip, nothing measured."""
    manifest = paths.RunTree(Path(results)).manifest
    problems = read_yaml(manifest, missing={}).get("problems") or []
    return next((line for line in problems if line.startswith(f"{ALL_CASES_SKIPPED}:")), None)
