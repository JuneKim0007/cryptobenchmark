"""One way to stop a child started with start_new_session=True: SIGTERM to its group, its grace to end, then SIGKILL."""
from __future__ import annotations

import os
import signal
import subprocess

from cryptobench.shared.wait.until import until

# a pipeline.py child's time to stop its device test and write its partial manifest
PIPELINE_GRACE_SECONDS = 120
POLL_SECONDS = 0.5


def stop(process: subprocess.Popen, grace: float, poll: float = POLL_SECONDS) -> None:
    """Returns once the process has ended; a Ctrl-C during the grace kills the group at once."""
    _signal(process, signal.SIGTERM)
    try:
        until(process.poll, lambda code: code is not None, poll, grace)
    except KeyboardInterrupt:
        pass
    if process.poll() is None:
        _signal(process, signal.SIGKILL)
    process.wait()


def _signal(process: subprocess.Popen, number: int) -> None:
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        pass
