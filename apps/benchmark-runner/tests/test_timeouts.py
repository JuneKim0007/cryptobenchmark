"""A tool child run by the device layer: inside its ceiling it returns, past it a coded timeout even when a grandchild holds its pipes; a
streamed child drains bad bytes and stops on a failed relay; a streamed run relays while it runs and logs what a captured one logs, once it ends."""
import subprocess
import sys
import time
import types

import pytest

from cryptobench.shared.device import adb, gradle_runner, timeouts
from cryptobench.shared.device.adb import Device, DeviceError
from testkit.capture import log_records

SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]
NOT_UTF8 = "import sys; sys.stdout.buffer.write(b'\\xff bad\\n' + b'x' * 300000 + b'\\nlast\\n'); sys.stderr.write('err\\n')"
GRANDCHILD = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']); time.sleep(20)"
TOOL = ("import sys, time\nprint('probe.yaml')\nprint('warning: reuse_refused: key differs', file=sys.stderr, flush=True)\n"
        "print('not_converted: a: no row', file=sys.stderr, flush=True)\nsys.stdout.write('x' * 1048576 + '\\n')\n"
        "time.sleep(0.3)\nopen(sys.argv[1], 'w').close()\n")
INSTRUMENT = """#!{python}
import sys
print("INSTRUMENTATION_STATUS: test=measure[a]")
print("INSTRUMENTATION_STATUS: test=measure[a]")
print("INSTRUMENTATION_STATUS: other=x")
print("adb: a warning", file=sys.stderr)
print("OK (1 test)")
"""
INSTALL = "import sys\nprint('> Task :android:installRelease')\nprint('* What went wrong:', file=sys.stderr)\nprint('no device', file=sys.stderr)\nsys.exit(1)\n"
TOOL_RECORDS = [("notice", "reuse_refused", "key differs"), ("notice", "not_converted", "a: no row")]


class Tool:
    """A host tool (gradle_runner.run) or a device command whose child is a Python script; relayed lines and logged events collected."""

    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.patch, self.relayed, self.ended = tmp_path, monkeypatch, [], tmp_path / "ended"
        monkeypatch.setattr(gradle_runner, "WRAPPER", type(tmp_path)(sys.executable))
        monkeypatch.setattr(gradle_runner, "_command", lambda *_a, **_k: [sys.executable, "-c", TOOL, str(self.ended)])

    def ceiling(self, step, seconds, drain=None):
        self.patch.setitem(timeouts.SECONDS, step, seconds)
        if drain is not None:
            self.patch.setattr(timeouts, "DRAIN_AFTER_KILL", drain)
        return self

    def gradle(self, stream):
        with log_records("events") as events:
            lines = gradle_runner.run("", False, stream, main_class="ProbeKt")
        return lines, [(e.outcome, e.data["code"], e.detail) for e in events]

    def watched(self):
        process = subprocess.Popen(SLEEP, stdout=subprocess.PIPE, text=True)
        with timeouts.watched("instrument", process, SLEEP):
            process.stdout.read()
            process.wait()

    def no_record_while_running(self):
        written = []
        self.patch.setattr(gradle_runner.process_log, "adopt", lambda output: written.append((self.ended.exists(), output)))
        self.patch.setattr(gradle_runner, "relay", lambda line: self.relayed.append((self.ended.exists(), line)))
        gradle_runner.run("", False, True, main_class="BenchKt")
        return written

    def device(self):
        fake = self.tmp / "adb"
        fake.write_text(INSTRUMENT.format(python=sys.executable))
        fake.chmod(0o755)
        phone = Device(self.tmp, True, False)
        phone.adb = fake
        self.patch.setattr(adb, "relay", self.relayed.append)
        self.patch.setattr(adb.gradle_runner, "relay", self.relayed.append)
        return phone

    def instrument(self):
        with log_records("events") as events:
            output = self.device().instrument("CryptoBenchmark")
        return output, events

    def streamed_install(self):
        real = timeouts.streamed
        phone = self.device()
        self.patch.setattr(adb.timeouts, "streamed", lambda step, command, out, err, **o: real(step, [sys.executable, "-c", INSTALL], out, err))
        phone.install()

    def install(self, printed):
        self.patch.setattr(gradle_runner, "build", lambda *_a, **_k: types.SimpleNamespace(returncode=1, stdout=printed, stderr=""))
        Device(self.tmp, False, False).install()

    def state(self):
        steps = []
        self.patch.setattr(timeouts, "run", lambda step, command, **_o: steps.append(step) or subprocess.CompletedProcess(command, 0, "device\n", ""))
        return Device(self.tmp, False, False).state(), steps


def raising(error):
    def relay(_line):
        raise error
    return relay


def instrumented(result, tool):
    output, events = result
    return [line for line in tool.relayed if line.startswith("  ")] == ["  INSTRUMENTATION_STATUS: test=measure[a]", "  OK (1 test)"] \
        and "adb: a warning" in tool.relayed and len(tool.relayed) == 3 and events == [] \
        and output.count("INSTRUMENTATION_STATUS: test=measure[a]") == 2 and "INSTRUMENTATION_STATUS: other=x" in output


PROCESS = pytest.mark.process


@pytest.mark.parametrize("act, outcome", [
    pytest.param(lambda t: timeouts.run("adb", [sys.executable, "-c", "print(1)"], capture_output=True, text=True).stdout, "1\n",
                 id="run-inside-its-ceiling-returns", marks=PROCESS),
    pytest.param(lambda t: t.ceiling("adb", 0.2) and timeouts.run("adb", SLEEP), (timeouts.StepTimeout, "^timeout: adb ran past 0.2 s: "),
                 id="run-past-its-ceiling-is-coded", marks=PROCESS),
    pytest.param(lambda t: t.ceiling("instrument", 0.2).watched(), (timeouts.StepTimeout, None), id="watched-killed-at-its-ceiling", marks=PROCESS),
    pytest.param(lambda t: timeouts.streamed("gradle", [sys.executable, "-c", NOT_UTF8]),
                 lambda done, _t: done.returncode == 0 and done.stdout.startswith("\ufffd bad\n") and done.stdout.endswith("\nlast\n")
                 and done.stderr == "err\n", id="streamed-bad-byte-replaced-rest-drains", marks=PROCESS),
    pytest.param(lambda t: t.ceiling("gradle", 0.3, drain=0.3) and timeouts.streamed("gradle", [sys.executable, "-c", GRANDCHILD]),
                 (timeouts.StepTimeout, None),
                 id="streamed-held-by-a-grandchild-stops-at-its-ceiling", marks=PROCESS),
    pytest.param(lambda t: timeouts.streamed("gradle", [sys.executable, "-c", "import time; print('one', flush=True); time.sleep(20)"],
                                             out=raising(RuntimeError("terminal gone"))), (RuntimeError, "terminal gone"),
                 id="streamed-relay-fails-stops-and-raises", marks=PROCESS),
    pytest.param(lambda t: t.gradle(False), lambda r, _t: r[0][0] == "probe.yaml" and len(r[0][1]) == 1048576 and r[1] == TOOL_RECORDS,
                 id="gradle-captured-logs-its-records", marks=PROCESS),
    pytest.param(lambda t: t.gradle(True), lambda r, _t: r[0][0] == "probe.yaml" and len(r[0][1]) == 1048576 and r[1] == TOOL_RECORDS,
                 id="gradle-streamed-logs-the-same-records", marks=PROCESS),
    pytest.param(lambda t: t.no_record_while_running(),
                 lambda written, t: t.relayed == [(False, "warning: reuse_refused: key differs"), (False, "not_converted: a: no row")]
                 and written == [(True, "warning: reuse_refused: key differs\nnot_converted: a: no row")],
                 id="gradle-streamed-writes-no-record-while-it-runs", marks=PROCESS),
    pytest.param(lambda t: t.instrument(), instrumented, id="instrument-streamed-relays-each-status-once-logs-nothing", marks=PROCESS),
    pytest.param(lambda t: t.streamed_install(), (DeviceError, "^install_failed: no device; check the device's storage",
                                                  lambda t: sorted(t.relayed) == ["* What went wrong:", "> Task :android:installRelease", "no device"]),
                 id="install-streamed-failure-worded-as-captured", marks=PROCESS),
    pytest.param(lambda t: t.install("Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]\n"),
                 (DeviceError, "^install_failed: INSTALL_FAILED_INSUFFICIENT_STORAGE; "), id="install-failure-token"),
    pytest.param(lambda t: t.install("> Task :android:installRelease\n* What went wrong:\nno device\n"), (DeviceError, "^install_failed: no device; "),
                 id="install-failure-gradle-reason"),
    pytest.param(lambda t: t.state(), ("device", ["state"]), id="get-state-its-own-step"),
])
def test_tool_run(act, outcome, tmp_path, monkeypatch):
    tool, started = Tool(tmp_path, monkeypatch), time.monotonic()
    if isinstance(outcome, tuple) and isinstance(outcome[0], type):
        raised, match, after = (*outcome, None)[:3]
        with pytest.raises(raised, match=match):
            act(tool)
        assert after is None or after(tool)
    else:
        found = act(tool)
        assert outcome(found, tool) if callable(outcome) else found == outcome
    assert time.monotonic() - started < 5
