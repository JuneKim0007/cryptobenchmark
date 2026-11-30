import importlib, subprocess, sys, time

import pytest

import failure  # noqa: E402
from test_exit_line import line_of  # noqa: E402
from cryptobench.shared.device import timeouts  # noqa: E402
from cryptobench.shared.errors.coded import Coded  # noqa: E402
from cryptobench.shared.device.adb import DeviceError  # noqa: E402
from cryptobench.shared.settings.bundled import BundledError  # noqa: E402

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


KNOWN = [
    "cryptobench.shared.settings.config_check.ConfigCheckError", "cryptobench.stages.verification.scope.results.ScopeResultError", "cryptobench.stages.verification.scope.code_digest.CodeDigestError",
    "cryptobench.shared.device.timeouts.StepTimeout", "cryptobench.stages.measurement.session.dynamic_temperature.Terminated", "cryptobench.shared.errors.input_error.InputError",
    "cryptobench.shared.device.adb.DeviceError", "cryptobench.shared.device.identity.DeviceIdError", "cryptobench.shared.errors.failures.EnergyError",
    "cryptobench.shared.device.reconnect.DeviceGone",
    "cryptobench.shared.errors.failures.AllSkipped", "cryptobench.shared.errors.failures.CommandError", "cryptobench.shared.errors.failures.UsageError"]


def _class(name):
    module, _, attribute = name.rpartition(".")
    return getattr(importlib.import_module(module), attribute)


def test_the_known_failures_are_the_classes_marked_coded():
    assert sorted(f"{c.__module__}.{c.__name__}" for c in Coded.__subclasses__()) == sorted(KNOWN)


def test_a_marked_failure_carries_the_code_its_message_starts_with():
    assert (DeviceError("no_device: x").code, DeviceError("adb exited 1").code) == ("no_device", None)


@pytest.mark.parametrize("known", [_class(name) for name in KNOWN], ids=lambda c: c.__name__)
def test_a_known_failure_is_its_own_message_unchanged(known, capsys):
    assert line_of(known("some_code: a  spaced   message"), capsys) == "some_code: a  spaced   message"


def test_a_refused_bundled_list_is_an_input_error_and_still_its_own_line(capsys):
    error = BundledError("wrong_type: g.yaml: providers.bundled, expected a list of {artifact, create, alias?}")
    assert isinstance(error, ValueError) and error.code == "wrong_type"
    assert line_of(error, capsys) == str(error)


def test_a_known_failure_keeps_its_line_breaks_and_length(capsys):
    long = "device_failed: " + "x" * 600 + "\nsecond line"
    assert line_of(DeviceError(long), capsys) == long


def test_fail_prints_one_error_line_on_stderr_and_exits_1(capsys):
    with pytest.raises(SystemExit) as stopped:
        failure.fail("some_code: detail")
    assert stopped.value.code == 1 and capsys.readouterr() == ("", "error: some_code: detail\n")


def test_get_state_has_its_own_30_s_ceiling(monkeypatch, tmp_path):
    steps = []
    monkeypatch.setattr(timeouts, "run", lambda step, command, **_o: steps.append(step) or subprocess.CompletedProcess(command, 0, "device\n", ""))
    assert timeouts.SECONDS["state"] == 30
    from cryptobench.shared.device.adb import Device
    assert Device(tmp_path, False, False).state() == "device" and steps == ["state"]
