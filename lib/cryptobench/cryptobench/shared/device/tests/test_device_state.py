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


def test_a_refused_check_before_the_run_is_the_failure_and_exits_69(tmp_path):
    with pytest.raises(DeviceError) as refused:
        state.checked(Phone(), tmp_path, {"airplane": {"action": "refuse", "want": "enabled"}}, state.BEFORE)
    assert str(refused.value).startswith("airplane_mode_off: before: airplane disabled, the run's deviceState.airplane asks want enabled")
    assert exit_of(refused.value.code) == 69


def test_after_the_run_a_refuse_is_a_warning_and_a_warn_always_is(tmp_path, capsys):
    rules = {"battery": {"action": "refuse", "minPercent": 95}, "phoneFree": {"action": "warn", "minGb": 100}}
    state.checked(Phone(), tmp_path, rules, state.AFTER, "manafa")
    out = capsys.readouterr().out
    assert "warning: battery_low: after: battery 80%" in out and "warning: phone_storage_low: after: phoneFree 50.0" in out


def test_a_full_battery_meets_any_minimum_and_a_met_rule_says_nothing(tmp_path, capsys):
    full = OUT.replace("level=80", "level=60").replace("status=2", "status=5")
    state.checked(Phone(full), tmp_path, {"battery": {"action": "refuse", "minPercent": 95}, "brightness": {"action": "refuse", "value": 1}}, state.BEFORE)
    assert "warning" not in capsys.readouterr().out


def test_an_unknown_reading_of_a_configured_check_is_device_state_unknown_never_a_violation(tmp_path, capsys):
    state.checked(Phone(OUT.replace("traces=0", "traces=")), tmp_path, {"perfetto": {"action": "refuse", "max": 0}}, state.BEFORE)
    assert "device_state_unknown: before: perfetto: no reading" in capsys.readouterr().out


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
