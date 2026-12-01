"""The device state: every check read and recorded; only a check the run's deviceState names is judged; refuse before the run is the
failure (exit 69), after it a warning; an unknown reading is device_state_unknown, never a violation; a host run reads the host disk."""
import pytest

from cryptobench.shared.device import state
from cryptobench.shared.device.adb import DeviceError
from cryptobench.shared.errors.glossary import exit_of
from testkit.fakes.device import ScriptedShell

OUT = ("airplane=0\nlevel=80\nstatus=2\nac=true\nbrightness=1\nbrightnessmode=0\nstayon=7\nscreen=Awake\nbusy=\nfreekb=52428800\ntraces=0\n")
FULL = OUT.replace("level=80", "level=60").replace("status=2", "status=5")
UNREADABLE = DeviceError("adb_failed: shell exited 1")
READ = {"airplane": "disabled", "acPower": "enabled", "battery": {"level": 80, "full": False}, "brightness": 1, "adaptiveBrightness": "disabled",
        "stayAwake": "enabled", "screen": "awake", "phoneFree": 50.0, "hostFree": 200.0, "perfetto": 0, "appRunning": "disabled"}
RECORDED = ("device_state: before: airplane disabled, acPower enabled, battery 80%, brightness 1, adaptiveBrightness disabled, stayAwake enabled, "
            "screen awake, phoneFree 50.0, hostFree 200.0, perfetto 0, appRunning disabled")


def phone(output):
    return None if output is None else ScriptedShell({"pidof": "", "": output})


@pytest.mark.parametrize("host_disk", [200.0], indirect=True, ids=["host-200"])
@pytest.mark.parametrize("output, rules, when, expected", [
    (OUT, {}, state.BEFORE, {"snapshot": {"before": READ, "rules": {}}, "lines": [RECORDED]}),
    (OUT, {"airplane": {"action": "refuse", "want": "enabled"}}, state.BEFORE,
     {"refused": "airplane_mode_off: before: airplane disabled, the run's deviceState.airplane asks want enabled", "exit": 69, "kept": "disabled",
      "lines": ["device_state: before: "]}),
    (OUT, {"battery": {"action": "refuse", "minPercent": 95}, "phoneFree": {"action": "warn", "minGb": 100}}, state.AFTER,
     {"lines": ["device_state: after: ", "warning: battery_low: after: battery 80%", "warning: phone_storage_low: after: phoneFree 50.0"]}),
    (FULL, {"battery": {"action": "refuse", "minPercent": 95}, "brightness": {"action": "refuse", "value": 1}}, state.BEFORE,
     {"lines": ["device_state: before: "]}),
    (OUT.replace("traces=0", "traces="), {"perfetto": {"action": "refuse", "max": 0}}, state.BEFORE,
     {"lines": ["device_state: before: ", "notice: device_state_unknown: before: perfetto: no reading"]}),
    (OUT, {"airplane": {"action": "record", "want": "enabled"}}, state.BEFORE, {"lines": ["device_state: before: "]}),
    (OUT, {}, state.AFTER, {"lines": ["device_state: after: "]}),
    (UNREADABLE, {}, state.AFTER, {"snapshot": {}, "lines": ["notice: device_state_unknown: after: adb_failed: shell exited 1"]}),
    (UNREADABLE, {}, state.BEFORE, {"refused": "adb_failed", "exit": 1, "lines": []}),
    (None, {}, state.BEFORE, {"snapshot": {"before": {"hostFree": 200.0}, "rules": {}}}),
], ids=["no-rules-recorded-nothing-judged", "refuse-before-exits-69", "after-refuse-and-warn-are-warnings", "full-battery-and-met-rule",
        "unknown-reading", "record-only", "after-only-reads", "after-read-failure-is-unknown", "before-read-failure-fails-the-run",
        "host-reads-the-host-disk-only"])
def test_checked(output, rules, when, expected, host_disk, tmp_path, capsys):
    device, kept = phone(output), {}
    if "refused" in expected:
        with pytest.raises(DeviceError, match=f"^{expected['refused']}") as stopped:
            state.checked(device, tmp_path, rules, when, into=kept)
        assert exit_of(stopped.value.code) == expected["exit"] and kept.get(when, {}).get("airplane") == expected.get("kept")
    else:
        snapshot = state.checked(device, tmp_path, rules, when, "manafa" if rules else None, into=kept)
        assert "snapshot" not in expected or snapshot == expected["snapshot"]
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == len(expected.get("lines", printed)) and all(line.startswith(want) for line, want in zip(printed, expected.get("lines", [])))
    assert device is None or not device.stopped


@pytest.mark.parametrize("host_disk", [None], indirect=True, ids=["real"])
def test_the_host_disk_is_read_on_the_nearest_existing_parent(tmp_path):
    assert state.host_free(tmp_path / "not" / "yet") > 0
