"""stop(): SIGTERM to the child's group, its grace, then SIGKILL; a Ctrl-C during the grace kills at once; a child already gone is waited for."""
import subprocess
import sys
import time

import pytest

from cryptobench.shared.process.stop import stop
from testkit.fakes.clock import FakeClock

HONOURS = "import time\ntime.sleep(60)\n"
DEAF = "import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('deaf', flush=True)\ntime.sleep(60)\n"
GONE = "pass"


def interrupt(_seconds):
    raise KeyboardInterrupt


@pytest.mark.process
@pytest.mark.parametrize("script, grace, ctrl_c, returncode, took", [
    (HONOURS, 30, False, -15, (0, 10)),
    (DEAF, 0.5, False, -9, (0.5, 10)),
    (DEAF, 60, True, -9, (0, 10)),
    (GONE, 60, False, 0, (0, 10)),
], ids=["honours-sigterm-before-the-grace", "deaf-killed-once-the-grace-passed", "ctrl-c-during-the-grace-kills-at-once", "already-gone-only-waited"])
def test_stop(script, grace, ctrl_c, returncode, took, monkeypatch):
    process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True, start_new_session=True)
    if script == DEAF:
        assert process.stdout.readline().strip() == "deaf"
    if script == GONE:
        process.wait()
    if ctrl_c:
        FakeClock(monkeypatch, interrupt)
    begun = time.monotonic()
    stop(process, grace, 0.05)
    assert process.returncode == returncode and took[0] <= time.monotonic() - begun < took[1]
