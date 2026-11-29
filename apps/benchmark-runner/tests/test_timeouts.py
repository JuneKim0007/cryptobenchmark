import importlib, subprocess, sys, time

import pytest
import yaml

import pipeline  # noqa: E402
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


@pytest.mark.parametrize("error, line", [
    (DeviceError("no_device: x"), "no_device: x"),
    (timeouts.StepTimeout("timeout: adb ran past 1 s: adb"), "timeout: adb ran past 1 s: adb"),
    (subprocess.CalledProcessError(2, ["python3", "analyze.py"]), "subprocess_failed: python3 analyze.py exited 2"),
    (KeyError("files"), "internal_error: KeyError: 'files'"),
    (yaml.YAMLError("bad\nyaml"), "internal_error: YAMLError: bad yaml"),
])
def test_an_error_the_run_did_not_survive_is_one_line(error, line):
    assert pipeline.failure_line(error) == line


KNOWN = [
    "cryptobench.stages.configuration.config_check.ConfigCheckError", "cryptobench.stages.verification.scope.results.ScopeResultError", "cryptobench.stages.verification.scope.code_digest.CodeDigestError",
    "cryptobench.shared.device.timeouts.StepTimeout", "cryptobench.stages.measurement.session.dynamic_temperature.Terminated", "cryptobench.shared.errors.input_error.InputError",
    "cryptobench.shared.device.adb.DeviceError", "cryptobench.shared.device.identity.DeviceIdError", "cryptobench.shared.errors.failures.EnergyError",
    "cryptobench.shared.device.reconnect.DeviceGone",
    "cryptobench.shared.errors.failures.AllSkipped", "cryptobench.shared.errors.failures.CommandError"]


def _class(name):
    module, _, attribute = name.rpartition(".")
    return getattr(importlib.import_module(module), attribute)


def test_the_known_failures_are_the_classes_marked_coded():
    assert sorted(f"{c.__module__}.{c.__name__}" for c in Coded.__subclasses__()) == sorted(KNOWN)


def test_a_marked_failure_carries_the_code_its_message_starts_with():
    assert (DeviceError("no_device: x").code, DeviceError("adb exited 1").code) == ("no_device", None)


@pytest.mark.parametrize("known", [_class(name) for name in KNOWN], ids=lambda c: c.__name__)
def test_a_known_failure_is_its_own_message_unchanged(known):
    assert pipeline.failure_line(known("some_code: a  spaced   message")) == "some_code: a  spaced   message"


def test_a_refused_bundled_list_is_an_input_error_and_still_its_own_line():
    error = BundledError("wrong_type: g.yaml: providers.bundled, expected a list of {artifact, create, alias?}")
    assert isinstance(error, ValueError) and error.code == "wrong_type"
    assert pipeline.failure_line(error) == str(error)


def test_a_known_failure_keeps_its_line_breaks_and_length():
    long = "device_failed: " + "x" * 600 + "\nsecond line"
    assert pipeline.failure_line(DeviceError(long)) == long


def test_an_unknown_failure_is_one_line_cut_at_500_characters():
    line = pipeline.failure_line(RuntimeError("y" * 600 + "\nz"))
    assert line == "internal_error: RuntimeError: " + ("y" * 600 + " z")[:500]


def test_fail_prints_one_error_line_on_stderr_and_exits_1(capsys):
    with pytest.raises(SystemExit) as stopped:
        pipeline.fail("some_code: detail")
    assert stopped.value.code == 1 and capsys.readouterr() == ("", "error: some_code: detail\n")
