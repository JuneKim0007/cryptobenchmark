"""The device state: every check read and recorded; only a check the run's deviceState names is judged; refuse before the run is the
failure (exit 69), after it a warning; an unknown reading is device_state_unknown, never a violation."""
import re
from pathlib import Path

import pytest

from cryptobench.shared.device import state
from cryptobench.shared.device.adb import DeviceError
from cryptobench.shared.errors.glossary import exit_of

OUT = ("airplane=0\nlevel=80\nstatus=2\nac=true\nbrightness=1\nbrightnessmode=0\nstayon=7\nscreen=Awake\nbusy=\nfreekb=52428800\ntraces=0\n")
REPO = Path(__file__).resolve().parents[6]


class Phone:
    def __init__(self, output=OUT):
        self.output, self.stopped = output, False

    def shell(self, command):
        return "" if command.startswith("pidof") else self.output

    def force_stop(self):
        self.stopped = True


@pytest.fixture(autouse=True)
def disk(monkeypatch):
    monkeypatch.setattr(state, "host_free", lambda _root: 200.0)


def test_with_no_rules_every_check_is_recorded_and_nothing_judged(tmp_path, capsys):
    phone = Phone()
    snapshot = state.checked(phone, tmp_path, {}, state.BEFORE)
    assert snapshot["before"] == {"airplane": "disabled", "acPower": "enabled", "battery": {"level": 80, "full": False}, "brightness": 1,
                                  "adaptiveBrightness": "disabled", "stayAwake": "enabled", "screen": "awake", "phoneFree": 50.0,
                                  "hostFree": 200.0, "perfetto": 0, "appRunning": "disabled"}
    assert phone.stopped and snapshot["rules"] == {}
    assert capsys.readouterr().out.splitlines() == ["device_state: before: airplane disabled, acPower enabled, battery 80%, brightness 1, "
                                                    "adaptiveBrightness disabled, stayAwake enabled, screen awake, phoneFree 50.0, hostFree 200.0, "
                                                    "perfetto 0, appRunning disabled"]


FULL = OUT.replace("level=80", "level=60").replace("status=2", "status=5")


@pytest.mark.parametrize("output, rules, when, refused, lines", [
    (OUT, {"airplane": {"action": "refuse", "want": "enabled"}}, state.BEFORE,
     "airplane_mode_off: before: airplane disabled, the run's deviceState.airplane asks want enabled", []),
    (OUT, {"battery": {"action": "refuse", "minPercent": 95}, "phoneFree": {"action": "warn", "minGb": 100}}, state.AFTER, None,
     ["warning: battery_low: after: battery 80%", "warning: phone_storage_low: after: phoneFree 50.0"]),
    (FULL, {"battery": {"action": "refuse", "minPercent": 95}, "brightness": {"action": "refuse", "value": 1}}, state.BEFORE, None, []),
    (OUT.replace("traces=0", "traces="), {"perfetto": {"action": "refuse", "max": 0}}, state.BEFORE, None,
     ["notice: device_state_unknown: before: perfetto: no reading"]),
    (OUT, {"airplane": {"action": "record", "want": "enabled"}}, state.BEFORE, None, []),
], ids=["refuse-before-exits-69", "after-refuse-and-warn-are-warnings", "full-battery-and-met-rule", "unknown-reading", "record-only"])
def test_a_configured_check_is_judged(tmp_path, capsys, output, rules, when, refused, lines):
    if refused:
        kept = {}
        with pytest.raises(DeviceError, match=f"^{refused}") as stopped:
            state.checked(Phone(output), tmp_path, rules, when, into=kept)
        assert exit_of(stopped.value.code) == 69 and kept[when]["airplane"] == "disabled"
    else:
        state.checked(Phone(output), tmp_path, rules, when, "manafa")
    printed = capsys.readouterr().out.splitlines()[1:]
    assert len(printed) == len(lines) and all(line.startswith(want) for line, want in zip(printed, lines))


class Unreadable(Phone):
    def shell(self, command):
        raise DeviceError("adb_failed: shell exited 1")


@pytest.mark.parametrize("phone, when, stopped, line", [
    (Phone(), state.BEFORE, True, "device_state: before: "),
    (Phone(), state.AFTER, False, "device_state: after: "),
    (Unreadable(), state.AFTER, False, "notice: device_state_unknown: after: adb_failed: shell exited 1"),
], ids=["before-stops-the-run-s-own-first", "after-only-reads", "after-read-failure-is-unknown-not-a-failed-run"])
def test_the_read(tmp_path, capsys, phone, when, stopped, line):
    state.checked(phone, tmp_path, {}, when)
    assert phone.stopped == stopped and capsys.readouterr().out.startswith(line)


def test_a_before_read_failure_fails_the_run(tmp_path):
    with pytest.raises(DeviceError, match="^adb_failed"):
        state.checked(Unreadable(), tmp_path, {}, state.BEFORE)


def test_a_host_run_reads_the_host_disk_only(tmp_path):
    assert state.checked(None, tmp_path, {}, state.BEFORE)["before"] == {"hostFree": 200.0}


def test_the_host_disk_is_read_on_the_nearest_existing_parent(tmp_path, monkeypatch):
    monkeypatch.undo()
    assert state.host_free(tmp_path / "not" / "yet") > 0


def test_the_check_keys_are_kotlin_s(tmp_path):
    kotlin = (REPO / "apps/benchmark/modules/config/src/main/kotlin/global/dto/DeviceState.kt").read_text()
    block = re.search(r"val CHECKS: Map<String, Pair<String, List<String>>> = linkedMapOf\((.*?)\n        \)", kotlin, re.S).group(1)
    pairs = re.findall(r'"(\w+)" to \("(\w+)"', block)
    assert pairs == [(key, value_key) for key, (value_key, _code, _read) in state.CHECKS.items()]
    assert re.search(r'val ACTIONS = listOf\("refuse", "warn", "record"\)', kotlin) and (state.REFUSE, state.WARN, state.RECORD) == ("refuse", "warn", "record")
