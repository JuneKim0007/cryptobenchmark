"""A lost adb transport mid-run (`device unauthorized`): waited for, the same case held and launched again,
never a failed case; past the bound the run stops."""
import json, re, types

import pytest

from cryptobench.shared import paths
from cryptobench.shared.device import reconnect, timeouts
from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.device import adb as device_module
from testkit.fakes.clock import FakeClock
from testkit.fakes.device import CUT, Phone
from test_device_benchmark_flow import OPTIONS, measured
from test_thermal_gate import GATE

SKIN = """Thermal Status: 0
HAL Ready: true
Current temperatures from HAL:
\tTemperature{mValue=30.0, mType=3, mName=VIRTUAL-SKIN, mStatus=0}
"""


# adb shell exited 1 with no words of its own and the clocks read cut after 3 cores
PARTIAL = "cpu0 1 sched_pixel 300000 300000 2000000\ncpu1 1 sched_pixel 300000 300000 2000000\ncpu2 1"


class CuttingPhone(Phone):
    """Cuts the transport inside the first process's clocks read: adb shell exits 1 with partial output and no words of its own."""

    def __init__(self, folder, polls, **options):
        super().__init__(folder, thermal=SKIN, **options)
        self.cut, self.polls, self.states = True, polls, []

    def shell(self, command):
        if self.cut and command.startswith("for c in /sys"):
            self.cut = False
            self.log.append("clocks cut")
            return device_module.Device.run(self, "shell", command).stdout
        return super().shell(command)

    def raw(self, *arguments, step="adb"):
        if arguments[0] == "get-state":
            self.states.append(self.polls)
            if self.polls == 0:
                return types.SimpleNamespace(returncode=0, stdout="device\n", stderr="")
            self.polls -= 1
            return types.SimpleNamespace(returncode=1, stdout="", stderr="")
        return types.SimpleNamespace(returncode=1, stdout=PARTIAL, stderr="")


def names(results):
    return [b["name"] for b in json.loads((results / "benchmark/benchmarkData.json").read_text())["benchmarks"]]


B_LOST = ("b", 3, 1)
LAUNCHED = ["instrument CryptoBenchmark a", "instrument CryptoBenchmark dropped", "instrument CryptoBenchmark b", "instrument CryptoBenchmark c",
            "instrument CryptoBenchmark d"]
UNSTABLE = f"device_unstable: b: lost {reconnect.SAME_CASE_LOSSES} times in a row; check the cable or the case"


# (the Phone's knobs or the cutting phone, run, the run's stop: (its whole line, exit)) -> expect
@pytest.mark.parametrize("phone, run, stopped, expect", [
    ({"lost_at": B_LOST}, {"launchRetries": 1}, None, {
        "unwanted": [], "launched": LAUNCHED, "states": [3, 2, 1, 0], "data": ["measure[a]", "measure[b]", "measure[c]", "measure[d]"],
        "out": ["notice: device_back: after 30 s; the hold and launch of b again", "device_lost: adb shell "], "whys": [("b", 1, "device_lost")]}),
    ({"lost_at": ("b", 10**6, 1)}, {"launchRetries": 1}, (r"device_lost: .*not back after 60 s.*run stopped", None),
     {"data": ["measure[a]"]}),
    ({"lost_at": ("b", 1, reconnect.SAME_CASE_LOSSES - 1)}, {"launchRetries": 1}, None, {"unwanted": [], "b_launched": 1}),
    ({"lost_at": ("b", 1, reconnect.SAME_CASE_LOSSES)}, {"launchRetries": 1}, (re.escape(UNSTABLE), 69), {"data": ["measure[a]"]}),
    ("cutting", {}, None, {"states": [2, 1, 0], "problems": [], "cut_before_clocks": True, "launched": ["instrument CryptoBenchmark a", "instrument CryptoBenchmark b"],
                           "data": ["measure[a]", "measure[b]"], "out": ["device_lost: adb get-state after adb shell: no answer"]}),
], ids=["lost-inside-am-instrument-waited-out-the-same-case-again-its-attempt-in-rejected", "still-gone-past-the-bound-stops-keeps-the-cases-before",
        "lost-fewer-times-in-a-row-than-the-bound-still-runs", "lost-the-bound-s-times-in-a-row-device-unstable",
        "a-clocks-read-cut-mid-shell-waited-out-the-process-runs"])
def test_a_lost_transport(tmp_path, monkeypatch, capsys, phone, run, stopped, expect):
    FakeClock(monkeypatch)
    device = CuttingPhone(tmp_path, 2) if phone == "cutting" else Phone(tmp_path, cases=("a", "b", "c", "d"), thermal=SKIN, **phone)
    monkeypatch.setattr("test_device_benchmark_flow.OPTIONS", types.SimpleNamespace(**{**vars(OPTIONS), "reconnect_wait_minutes": 1,
                                                                                         "reconnect_poll_seconds": 10}))
    results, problems = tmp_path / "results", []
    if stopped:
        with pytest.raises(reconnect.DeviceGone) as raised:
            measured(tmp_path, monkeypatch, {"thermalGate": GATE, **run}, phone=device)
        assert type(raised.value).__name__ == "DeviceGone" and re.fullmatch(stopped[0], str(raised.value), re.DOTALL)
        assert stopped[1] is None or exit_of(raised.value.code) == stopped[1]
    else:
        _phone, _files, problems, results = measured(tmp_path, monkeypatch, {"thermalGate": GATE, **run}, phone=device)
    out, launched = capsys.readouterr().out, [s for s in device.log if s.startswith("instrument ")]
    checks = {
        "unwanted": lambda: [p for p in problems if p.startswith(("case_failed", "temperature_unreadable", "not_measured", "device_unstable"))],
        "launched": lambda: launched, "states": lambda: device.states, "data": lambda: names(results), "problems": lambda: problems,
        "out": lambda: [line for line in expect["out"] if line in out], "b_launched": lambda: launched.count("instrument CryptoBenchmark b"),
        "whys": lambda: [(w["case"], w["attempt"], w["findings"][0]["code"]) for w in map(read_yaml, paths.RunTree(results).rejected.rglob(paths.WHY))],
        "cut_before_clocks": lambda: device.log.index("clocks cut") < device.log.index("clocks"),
    }
    assert {key: checks[key]() for key in expect} == expect


def device_answering(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(timeouts, "run", lambda _step, command, **_o: answer(command))
    return device_module.Device(tmp_path, False, False)


def answered(returncode, stdout="", stderr=""):
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def by_call(shell=None, get_state=None, instrument=None):
    return lambda command: {"instrument": instrument, "get-state": get_state}.get(
        "instrument" if "instrument" in command else command[1], shell)


# (adb's answers, the call) -> DeviceLost, the command failure or its result
@pytest.mark.parametrize("answer, call, raised", [
    (lambda _c: answered(1, stderr="error: device offline\n"), lambda d: d.run("pull", "/x", "y", check=False),
     (device_module.DeviceLost, r"^device_lost: adb pull /x y: device offline$")),
    (by_call(instrument=answered(0, CUT), get_state=answered(1, stderr="error: no devices/emulators found\n")),
     lambda d: d.instrument("CryptoBenchmark", "-e", "case", "a", step="case"),
     (device_module.DeviceLost, "device_lost: adb get-state after am instrument CryptoBenchmark: no answer")),
    (lambda _c: answered(1, CUT, "error: closed\n"), lambda d: d.instrument("CryptoBenchmark", step="case"),
     (device_module.DeviceLost, r"^device_lost: adb shell am instrument: error: closed$")),
    (lambda _c: answered(1, "OK (1 test)\n", "error: closed\n"), lambda d: d.instrument("CryptoBenchmark", step="case"),
     (device_module.DeviceLost, r"^device_lost: adb shell am instrument: error: closed$")),
    (by_call(answered(1, PARTIAL), answered(1)), lambda d: d.shell("for c in /sys/devices/system/cpu/cpu[0-9]*; do ..."),
     (device_module.DeviceLost, r"^device_lost: adb get-state after adb shell: no answer$")),
    (by_call(answered(1, PARTIAL), answered(1)), lambda d: d.run("shell", "ls", check=False), (device_module.DeviceLost, None)),
    (by_call(answered(1, PARTIAL), answered(0, "device\n")), lambda d: d.shell("ls"), (device_module.DeviceError, "^adb shell ls: cpu0 1")),
    (by_call(answered(1, PARTIAL), answered(0, "device\n")), lambda d: d.run("shell", "ls", check=False).returncode, 1),
], ids=["any-adb-call-meeting-a-lost-transport", "a-cut-instrumentation-with-the-device-gone-not-a-failed-test",
        "instrumentation-exiting-with-adb-s-lost-words", "lost-words-even-after-ok", "a-wordless-failure-device-gone", "a-wordless-run-device-gone",
        "a-wordless-failure-device-attached-the-command-failure", "a-wordless-run-device-attached-its-exit"])
def test_an_adb_call(tmp_path, monkeypatch, answer, call, raised):
    device = device_answering(tmp_path, monkeypatch, answer)
    if not isinstance(raised, tuple):
        assert call(device) == raised
        return
    with pytest.raises(raised[0], match=raised[1]) as failed:
        call(device)
    assert raised[0] is not device_module.DeviceError or type(failed.value) is device_module.DeviceError
