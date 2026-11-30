import subprocess, sys, time

import pytest

from cryptobench.shared.device import timeouts  # noqa: E402

SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


def test_a_step_past_its_ceiling_is_a_coded_error_not_a_hang(monkeypatch):
    monkeypatch.setitem(timeouts.SECONDS, "adb", 0.2)
    with pytest.raises(timeouts.StepTimeout) as expired:
        timeouts.run("adb", SLEEP)
    assert str(expired.value).startswith("timeout: adb ran past 0.2 s: ")


def test_a_streamed_step_is_killed_at_its_ceiling(monkeypatch):
    monkeypatch.setitem(timeouts.SECONDS, "instrument", 0.2)
    process = subprocess.Popen(SLEEP, stdout=subprocess.PIPE, text=True)
    with pytest.raises(timeouts.StepTimeout):
        with timeouts.watched("instrument", process, SLEEP):
            process.stdout.read()
            process.wait()


def test_a_streamed_byte_that_is_not_utf_8_is_replaced_and_the_rest_still_drains():
    script = "import sys; sys.stdout.buffer.write(b'\\xff bad\\n' + b'x' * 300000 + b'\\nlast\\n'); sys.stderr.write('err\\n')"
    done = timeouts.streamed("gradle", [sys.executable, "-c", script])
    assert done.returncode == 0 and done.stdout.startswith("\ufffd bad\n") and done.stdout.endswith("\nlast\n") and done.stderr == "err\n"


def test_a_streamed_step_held_open_by_a_grandchild_still_stops_at_its_ceiling(monkeypatch):
    monkeypatch.setitem(timeouts.SECONDS, "gradle", 0.3)
    monkeypatch.setattr(timeouts, "DRAIN_AFTER_KILL", 0.3)
    holder = [sys.executable, "-c", "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']); time.sleep(20)"]
    started = time.monotonic()
    with pytest.raises(timeouts.StepTimeout):
        timeouts.streamed("gradle", holder)
    assert time.monotonic() - started < 5


def test_a_relay_that_fails_stops_the_streamed_step_and_its_error_is_raised():
    def relay(_line):
        raise RuntimeError("terminal gone")
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="terminal gone"):
        timeouts.streamed("gradle", [sys.executable, "-c", "import time; print('one', flush=True); time.sleep(20)"], out=relay)
    assert time.monotonic() - started < 5


def test_a_step_inside_its_ceiling_returns_its_result():
    assert timeouts.run("adb", [sys.executable, "-c", "print(1)"], capture_output=True, text=True).stdout == "1\n"


def test_get_state_has_its_own_30_s_ceiling(monkeypatch, tmp_path):
    steps = []
    monkeypatch.setattr(timeouts, "run", lambda step, command, **_o: steps.append(step) or subprocess.CompletedProcess(command, 0, "device\n", ""))
    assert timeouts.SECONDS["state"] == 30
    from cryptobench.shared.device.adb import Device
    assert Device(tmp_path, False, False).state() == "device" and steps == ["state"]
