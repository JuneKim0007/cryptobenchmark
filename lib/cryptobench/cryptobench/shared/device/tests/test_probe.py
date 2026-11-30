import os
import pathlib
import subprocess
import sys

import pytest

from cryptobench.shared.device import probe
from cryptobench.shared import paths
from cryptobench.shared.device.adb import DeviceError, DeviceLost
from cryptobench.shared.device.timeouts import expired
from cryptobench.shared.results.lock import DeviceLock

# hand-written: what adb devices -l prints for every state the probe classifies
LISTING = """* daemon not running; starting now at tcp:5038
* daemon started successfully
List of devices attached
56301AAAA00001         device usb:1-1 product:frankel model:Pixel_10 device:frankel transport_id:3
emulator-5554          device product:sdk_gphone64_arm64 model:sdk_gphone64_arm64 device:emu64a transport_id:1
R58N00000001           unauthorized usb:1-2 transport_id:4
192.168.1.5:5555       offline transport_id:5
????????????           no permissions (user in plugdev group; are your udev rules wrong?); see [http://developer.android.com/tools/device.html] usb:1-3 transport_id:6
0123456789ABCDEF       recovery usb:1-4 transport_id:7
emulator-5556          device product:sdk_gphone64_arm64 model:sdk_gphone64_arm64 device:emu64a transport_id:8
HT0000000002           device usb:2-1 product:x model:Old_Phone device:x transport_id:9

"""


def getprop(**props):
    return "".join(f"[{key}]: [{value}]\n" for key, value in props.items())


PROPS = {
    "56301AAAA00001": getprop(**{"ro.serialno": "56301AAAA00001", "ro.product.model": "Pixel 10", "ro.build.version.sdk": "37", "sys.boot_completed": "1"}),
    "emulator-5554": getprop(**{"ro.kernel.qemu": "1", "ro.boot.qemu.avd_name": "cb-api33", "ro.product.model": "sdk_gphone64_arm64",
                                "ro.build.version.sdk": "33", "sys.boot_completed": "1", "ro.serialno": "EMULATOR35X1X11X0"}),
    "emulator-5556": getprop(**{"ro.boot.qemu": "1", "ro.build.version.sdk": "30", "sys.boot_completed": ""}),
    "HT0000000002": getprop(**{"ro.serialno": "unknown", "ro.product.model": "Old Phone", "ro.build.version.sdk": "26", "sys.boot_completed": "1"}),
}


PHONE_FEATURES = "feature:android.hardware.camera\nfeature:android.hardware.vulkan.level=1\n"


def fake_adb(listing=LISTING, props=PROPS, lost=(), flags=None):
    """flags: serial -> `pm list features` output, or a CompletedProcess for a failed call; unlisted serials list phone features."""
    def adb(*arguments, step="adb"):
        if arguments == ("devices", "-l"):
            return subprocess.CompletedProcess(arguments, 0, listing, "")
        serial = arguments[1]
        if serial in lost:
            return subprocess.CompletedProcess(arguments, 1, "", f"error: device '{serial}' not found")
        if arguments[2:] == probe.FEATURES:
            assert step == "features"
            answer = (flags or {}).get(serial, PHONE_FEATURES)
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, subprocess.CompletedProcess) else subprocess.CompletedProcess(arguments, 0, answer, "")
        assert arguments[2:] == ("shell", "getprop"), arguments
        return subprocess.CompletedProcess(arguments, 0, props[serial], "")
    return adb


def by_transport(rows):
    return {row.transport: row for row in rows}


def test_every_state_is_classified_with_its_code():
    rows = by_transport(probe.enumerate_devices(fake_adb()))
    codes = {serial: row.reason.split(":", 1)[0] if row.reason else "ready" for serial, row in rows.items()}
    assert codes == {"56301AAAA00001": "ready", "emulator-5554": "ready", "R58N00000001": "device_unauthorized",
                     "192.168.1.5:5555": "device_offline", "????????????": "device_no_permissions", "0123456789ABCDEF": "device_not_booted",
                     "emulator-5556": "device_not_booted", "HT0000000002": "ready"}
    assert rows["????????????"].state == "no permissions" and "plugdev" in rows["????????????"].reason


def test_keys_are_the_serialno_or_the_avd_and_an_untrusted_one_is_the_transport():
    rows = by_transport(probe.enumerate_devices(fake_adb()))
    assert rows["56301AAAA00001"].key == "56301AAAA00001" and rows["56301AAAA00001"].note is None
    assert (rows["emulator-5554"].key, rows["emulator-5554"].kind, rows["emulator-5554"].sdk) == ("emulator:cb-api33", "emulator", 33)
    assert rows["HT0000000002"].key == "HT0000000002" and rows["HT0000000002"].note.startswith("unstable_id: HT0000000002: ro.serialno is unknown")
    assert (rows["192.168.1.5:5555"].connection, rows["56301AAAA00001"].connection, rows["emulator-5554"].connection) == ("tcp", "usb", "emulator")


def test_two_devices_with_one_serialno_are_both_unstable():
    props = {**PROPS, "HT0000000002": PROPS["56301AAAA00001"]}
    rows = by_transport(probe.enumerate_devices(fake_adb(props=props)))
    assert [rows[s].key for s in ("56301AAAA00001", "HT0000000002")] == ["56301AAAA00001", "HT0000000002"]
    assert all(rows[s].note.startswith(f"unstable_id: {s}: 56301AAAA00001 names 2 devices") for s in ("56301AAAA00001", "HT0000000002"))


def test_an_emulator_without_an_avd_name_is_unstable():
    props = {**PROPS, "emulator-5554": getprop(**{"ro.kernel.qemu": "1", "ro.build.version.sdk": "26", "sys.boot_completed": "1"})}
    row = by_transport(probe.enumerate_devices(fake_adb(props=props)))["emulator-5554"]
    assert row.key == "emulator-5554" and row.note.startswith("unstable_id: emulator-5554: the emulator names no AVD")


def test_a_device_lost_before_its_getprop_is_offline():
    row = by_transport(probe.enumerate_devices(fake_adb(lost=("56301AAAA00001",))))["56301AAAA00001"]
    assert row.reason.startswith("device_offline: 56301AAAA00001 did not answer getprop")


def test_a_failed_listing_is_coded():
    dead = lambda *a: subprocess.CompletedProcess(a, 1, "", "cannot connect to daemon at tcp:5038")
    with pytest.raises(DeviceLost, match="^device_lost: adb devices -l: cannot connect to daemon"):
        probe.enumerate_devices(dead)
    odd = lambda *a: subprocess.CompletedProcess(a, 1, "", "unexpected")
    with pytest.raises(DeviceError, match="^adb devices -l: unexpected"):
        probe.enumerate_devices(odd)


def test_nothing_attached_is_an_empty_listing():
    assert probe.enumerate_devices(fake_adb(listing="List of devices attached\n\n")) == []
    assert probe.listing([], {}) == ["devices:   0 ready, 0 not ready"]


def test_the_listing_shows_aliases_then_each_reason_and_note():
    lines = probe.listing(probe.enumerate_devices(fake_adb()), {"pixel10": "56301AAAA00001"})
    assert lines[0] == "devices:   3 ready, 5 not ready"
    assert lines[1].split() == ["key", "alias", "kind", "form", "model", "api", "connection", "state"]
    assert lines[2].split()[:4] == ["56301AAAA00001", "pixel10", "physical", "phone"]
    assert any(line.startswith("  device_unauthorized: R58N00000001 is unauthorized; unlock") for line in lines)
    assert any(line.startswith("  unstable_id: HT0000000002") for line in lines)


@pytest.mark.parametrize("serial, props, kind", [
    ("emulator-5554", {}, "emulator"),
    ("R58N00000001", {"ro.boot.qemu": "1"}, "emulator"),
    ("R58N00000001", {"ro.kernel.qemu": "1"}, "emulator"),
    ("192.168.56.101:5555", {"ro.hardware": "vbox86"}, "emulator"),
    ("R58N00000001", {"ro.hardware": "ranchu"}, "emulator"),
    ("R58N00000001", {"ro.hardware": "goldfish"}, "emulator"),
    ("R58N00000001", {"ro.hardware": "frankel", "ro.boot.qemu": "0"}, "physical"),
    ("R58N00000001", {}, "physical"),
])
def test_the_first_kind_signal_decides_and_none_is_physical(serial, props, kind):
    assert probe.kind_of(serial, props) == kind


GENYMOTION = "List of devices attached\n192.168.56.101:5555    device product:vbox86p model:Genymotion device:vbox86p transport_id:2\n"


@pytest.mark.parametrize("serialno, key, note", [
    ("GM0000000005", "GM0000000005", None),
    ("unknown", "192.168.56.101:5555", "unstable_id: 192.168.56.101:5555: the emulator names no AVD and ro.serialno is unknown"),
    (None, "192.168.56.101:5555", "unstable_id: 192.168.56.101:5555: the emulator names no AVD and ro.serialno is blank"),
])
def test_an_emulator_without_an_avd_is_keyed_by_its_serialno_and_unstable_without_one(serialno, key, note):
    props = {"ro.hardware": "vbox86", "ro.build.version.sdk": "30", "sys.boot_completed": "1", **({"ro.serialno": serialno} if serialno else {})}
    row = probe.enumerate_devices(fake_adb(listing=GENYMOTION, props={"192.168.56.101:5555": getprop(**props)}))[0]
    assert (row.kind, row.connection, row.key) == ("emulator", "emulator", key)
    assert row.note is None if note is None else row.note.startswith(note)


@pytest.mark.parametrize("flags, form", [
    ({"android.hardware.camera"}, "phone"),
    ({"android.software.leanback", "android.hardware.camera"}, "tv"),
    ({"android.hardware.type.watch"}, "wear"),
    ({"android.hardware.type.automotive"}, "auto"),
    ({"android.hardware.type.pc"}, "pc"),
    ({"org.chromium.arc", "android.hardware.type.pc"}, "chromeos"),
])
def test_the_first_declared_form_flag_decides_and_none_is_phone(flags, form):
    assert probe.form_of(flags) == form


def test_features_reads_flag_names_without_versions():
    assert probe.flag_names("feature:android.hardware.vulkan.level=1\nfeature:reqGlEsVersion=0x30002\n\nnoise\n") == \
        {"android.hardware.vulkan.level", "reqGlEsVersion"}


def test_the_form_comes_from_each_ready_transports_features():
    rows = by_transport(probe.enumerate_devices(fake_adb(flags={"emulator-5554": "feature:android.software.leanback\n"})))
    assert (rows["56301AAAA00001"].form, rows["emulator-5554"].form, rows["R58N00000001"].form) == ("phone", "tv", None)
    assert all(row.form_note is None for row in rows.values())


@pytest.mark.parametrize("answer, said", [
    (subprocess.CompletedProcess((), 1, "", "error: closed"), "device_lost: adb -s 56301AAAA00001 shell pm list features: error: closed"),
    (subprocess.CompletedProcess((), 1, "", "cmd: Can't find service: package"), "adb -s 56301AAAA00001 shell pm list features: cmd: Can't find"),
    ("Error: Could not access the Package Manager.\n", "adb -s 56301AAAA00001 shell pm list features listed no feature"),
])
def test_features_that_cannot_be_read_leave_the_row_ready_with_form_unknown(answer, said):
    rows = probe.enumerate_devices(fake_adb(flags={"56301AAAA00001": answer}))
    row = by_transport(rows)["56301AAAA00001"]
    assert row.ready and row.form is None and row.form_note.startswith(f"form_unknown: 56301AAAA00001: {said}")
    lines = probe.listing(rows, {})
    assert lines[2].split()[3] == "-" and any(line.startswith("  form_unknown: 56301AAAA00001: ") for line in lines)


def test_a_transport_that_has_not_booted_gets_no_form_note():
    flags = {"emulator-5556": subprocess.CompletedProcess((), 1, "", "cmd: Can't find service: package")}
    row = by_transport(probe.enumerate_devices(fake_adb(flags=flags)))["emulator-5556"]
    assert row.reason.startswith("device_not_booted") and row.form_note is None


def test_features_past_their_ceiling_leave_the_row_ready_with_form_unknown():
    timeout = expired("features", ["adb", "-s", "56301AAAA00001", *probe.FEATURES])
    row = by_transport(probe.enumerate_devices(fake_adb(flags={"56301AAAA00001": timeout})))["56301AAAA00001"]
    assert row.ready and row.form is None
    assert row.form_note.startswith("form_unknown: 56301AAAA00001: timeout: features ran past 30 s: adb -s 56301AAAA00001 shell pm list features")


HOLD = ("import sys; from cryptobench.shared import paths; from cryptobench.shared.results.lock import DeviceLock; "
        "DeviceLock.take_key(paths.phone_lock(sys.argv[1]), sys.argv[1]); print('held', flush=True); sys.stdin.read()")


def test_a_phone_a_run_holds_gets_no_features_call(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    holder = subprocess.Popen([sys.executable, "-c", HOLD, "56301AAAA00001"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "PYTHONPATH": str(pathlib.Path(paths.__file__).parents[3])})
    assert holder.stdout.readline().strip() == "held"
    calls, adb = [], fake_adb()
    try:
        rows = by_transport(probe.enumerate_devices(lambda *a, **k: calls.append(a) or adb(*a, **k)))
    finally:
        holder.stdin.close()
        holder.wait(10)
    assert ("-s", "56301AAAA00001", *probe.FEATURES) not in calls and ("-s", "emulator-5554", *probe.FEATURES) in calls
    row = rows["56301AAAA00001"]
    assert row.ready and row.form is None
    assert row.form_note.startswith(f"form_unknown: 56301AAAA00001: a run holds the phone (pid {holder.pid}), so the listing adds nothing on it")
    assert by_transport(probe.enumerate_devices(fake_adb()))["56301AAAA00001"].form == "phone"


def test_a_lock_file_whose_pid_has_ended_is_free(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    ended = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True).stdout.strip()
    paths.phone_lock("56301AAAA00001").parent.mkdir(parents=True)
    paths.phone_lock("56301AAAA00001").write_text(ended)
    assert DeviceLock.holder(paths.phone_lock("56301AAAA00001")) is None
    assert DeviceLock.holder(tmp_path / "absent") is None


def test_a_released_lock_file_naming_a_live_pid_is_free(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    paths.phone_lock("56301AAAA00001").parent.mkdir(parents=True)
    paths.phone_lock("56301AAAA00001").write_text(str(os.getppid()))
    assert DeviceLock.holder(paths.phone_lock("56301AAAA00001")) is None


READY = probe.DeviceRow("56301AAAA00001", "56301AAAA00001", "device", "physical", "Pixel 10", 37, "usb", "phone")
EMULATOR_ROW = probe.DeviceRow("emulator:cb-api33", "emulator-5554", "device", "emulator", "sdk", 33, "emulator", "phone")
LOCKED = probe.DeviceRow("R58N", "R58N", "unauthorized", connection="usb", reason="device_unauthorized: R58N is unauthorized; unlock it")


def test_the_only_ready_row_is_chosen_and_says_so(monkeypatch, capsys):
    monkeypatch.delenv("ANDROID_ADB_SERVER_PORT", raising=False)
    assert probe.chosen([READY, LOCKED], None) == READY
    assert "device_chosen: 56301AAAA00001 (Pixel 10, api 37, physical, phone, adb 56301AAAA00001) by the only ready device; 1 not ready" in capsys.readouterr().out


@pytest.mark.parametrize("rows, serial, refused", [
    ([READY, EMULATOR_ROW], None, "several_devices: 56301AAAA00001, emulator-5554; set ANDROID_SERIAL to one"),
    ([READY], "emulator-5554", "device_not_attached: ANDROID_SERIAL=emulator-5554; attached: 56301AAAA00001"),
    ([LOCKED], None, "device_unauthorized: R58N is unauthorized; unlock it"),
    ([READY, LOCKED], "R58N", "device_unauthorized: R58N is unauthorized; unlock it"),
    ([], None, "no_device: adb lists no device; attach one or start an emulator"),
])
def test_a_choice_that_cannot_be_made_is_refused_with_its_fix(rows, serial, refused):
    with pytest.raises(DeviceError) as stopped:
        probe.chosen(rows, serial)
    assert str(stopped.value) == refused


def test_android_serial_picks_its_row_by_transport_or_key(capsys):
    assert probe.chosen([READY, EMULATOR_ROW], "emulator:cb-api33") == EMULATOR_ROW and "by ANDROID_SERIAL" in capsys.readouterr().out


def test_the_chosen_transport_reaches_every_child_through_the_environment(tmp_path, monkeypatch):
    from cryptobench.shared.device.adb import Device
    monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    Device(tmp_path, False, False).connect(probe.chosen([READY, LOCKED], None))
    child = subprocess.run([sys.executable, "-c", "import os; print(os.environ['ANDROID_SERIAL'])"], capture_output=True, text=True)
    assert child.stdout.strip() == "56301AAAA00001"
