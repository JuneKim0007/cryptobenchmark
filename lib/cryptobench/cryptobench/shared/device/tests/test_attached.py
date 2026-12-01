"""The device probe: adb's listing classified into rows (state, key, kind, connection, form), the listing's lines, and the one device a run
chooses, whose transport every child gets as ANDROID_SERIAL."""
import os
import subprocess
from contextlib import nullcontext

import pytest

from cryptobench.shared.device import attached
from cryptobench.shared.device.adb import Device, DeviceError, DeviceLost
from cryptobench.shared.device.timeouts import expired
from testkit.fakes.lock import held_lock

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
GENYMOTION = "List of devices attached\n192.168.56.101:5555    device product:vbox86p model:Genymotion device:vbox86p transport_id:2\n"
PHONE = "56301AAAA00001"


def getprop(**props):
    return "".join(f"[{key}]: [{value}]\n" for key, value in props.items())


PROPS = {
    PHONE: getprop(**{"ro.serialno": PHONE, "ro.product.model": "Pixel 10", "ro.build.version.sdk": "37", "sys.boot_completed": "1"}),
    "emulator-5554": getprop(**{"ro.kernel.qemu": "1", "ro.boot.qemu.avd_name": "cb-api33", "ro.product.model": "sdk_gphone64_arm64",
                                "ro.build.version.sdk": "33", "sys.boot_completed": "1", "ro.serialno": "EMULATOR35X1X11X0"}),
    "emulator-5556": getprop(**{"ro.boot.qemu": "1", "ro.build.version.sdk": "30", "sys.boot_completed": ""}),
    "HT0000000002": getprop(**{"ro.serialno": "unknown", "ro.product.model": "Old Phone", "ro.build.version.sdk": "26", "sys.boot_completed": "1"}),
}


def genymotion(serialno):
    props = {"ro.hardware": "vbox86", "ro.build.version.sdk": "30", "sys.boot_completed": "1", **({"ro.serialno": serialno} if serialno else {})}
    return {"listing": GENYMOTION, "props": {"192.168.56.101:5555": getprop(**props)}}


def fake_adb(listing=LISTING, props=PROPS, lost=(), features=None, calls=None):
    """features: serial -> `pm list features` output, a CompletedProcess for a failed call, or an exception; others list a phone's."""
    def adb(*arguments, step="adb"):
        calls is None or calls.append(arguments)
        if arguments == ("devices", "-l"):
            return subprocess.CompletedProcess(arguments, 0, listing, "")
        serial = arguments[1]
        if serial in lost:
            return subprocess.CompletedProcess(arguments, 1, "", f"error: device '{serial}' not found")
        if arguments[2:] == attached.FEATURES:
            assert step == "features"
            answer = (features or {}).get(serial, "feature:android.hardware.camera\nfeature:android.hardware.vulkan.level=1\n")
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, subprocess.CompletedProcess) else subprocess.CompletedProcess(arguments, 0, answer, "")
        assert arguments[2:] == ("shell", "getprop"), arguments
        return subprocess.CompletedProcess(arguments, 0, props[serial], "")
    return adb


def failed(err):
    return subprocess.CompletedProcess((), 1, "", err)


FORM_UNKNOWN = f"form_unknown: {PHONE}: "
TIMEOUT = expired("features", ["adb", "-s", PHONE, *attached.FEATURES])


@pytest.mark.parametrize("adb, transport, expected", [
    ({}, PHONE, {"reason": None, "key": PHONE, "note": None, "connection": "usb", "form": "phone", "form_note": None}),
    ({}, "emulator-5554", {"reason": None, "key": "emulator:cb-api33", "kind": "emulator", "sdk": 33, "connection": "emulator"}),
    ({}, "R58N00000001", {"reason": "device_unauthorized", "form": None}),
    ({}, "192.168.1.5:5555", {"reason": "device_offline", "connection": "tcp"}),
    ({}, "????????????", {"reason": "device_no_permissions", "state": "no permissions", "reason_says": "plugdev"}),
    ({}, "0123456789ABCDEF", {"reason": "device_not_booted"}),
    ({}, "emulator-5556", {"reason": "device_not_booted"}),
    ({}, "HT0000000002", {"reason": None, "key": "HT0000000002", "note": "unstable_id: HT0000000002: ro.serialno is unknown"}),
    ({"props": {**PROPS, "HT0000000002": PROPS[PHONE]}}, "HT0000000002",
     {"key": "HT0000000002", "note": f"unstable_id: HT0000000002: {PHONE} names 2 devices"}),
    ({"props": {**PROPS, "HT0000000002": PROPS[PHONE]}}, PHONE, {"key": PHONE, "note": f"unstable_id: {PHONE}: {PHONE} names 2 devices"}),
    ({"props": {**PROPS, "emulator-5554": getprop(**{"ro.kernel.qemu": "1", "ro.build.version.sdk": "26", "sys.boot_completed": "1"})}},
     "emulator-5554", {"key": "emulator-5554", "note": "unstable_id: emulator-5554: the emulator names no AVD"}),
    ({"lost": (PHONE,)}, PHONE, {"reason": "device_offline", "reason_says": f"{PHONE} did not answer getprop"}),
    (genymotion("GM0000000005"), "192.168.56.101:5555", {"kind": "emulator", "connection": "emulator", "key": "GM0000000005", "note": None}),
    (genymotion("unknown"), "192.168.56.101:5555", {"kind": "emulator", "connection": "emulator", "key": "192.168.56.101:5555",
                                                    "note": "unstable_id: 192.168.56.101:5555: the emulator names no AVD and ro.serialno is unknown"}),
    (genymotion(None), "192.168.56.101:5555", {"kind": "emulator", "connection": "emulator", "key": "192.168.56.101:5555",
                                               "note": "unstable_id: 192.168.56.101:5555: the emulator names no AVD and ro.serialno is blank"}),
    ({"features": {"emulator-5554": "feature:android.software.leanback\n"}}, "emulator-5554", {"form": "tv", "every_form_note": None}),
    ({"features": {PHONE: failed("error: closed")}}, PHONE,
     {"reason": None, "form": None, "form_note": FORM_UNKNOWN + f"device_lost: adb -s {PHONE} shell pm list features: error: closed"}),
    ({"features": {PHONE: failed("cmd: Can't find service: package")}}, PHONE,
     {"reason": None, "form": None, "form_note": FORM_UNKNOWN + f"adb -s {PHONE} shell pm list features: cmd: Can't find"}),
    ({"features": {PHONE: "Error: Could not access the Package Manager.\n"}}, PHONE,
     {"reason": None, "form": None, "form_note": FORM_UNKNOWN + f"adb -s {PHONE} shell pm list features listed no feature"}),
    ({"features": {"emulator-5556": failed("cmd: Can't find service: package")}}, "emulator-5556", {"reason": "device_not_booted", "form_note": None}),
    ({"features": {PHONE: TIMEOUT}}, PHONE,
     {"reason": None, "form": None, "form_note": FORM_UNKNOWN + f"timeout: features ran past 30 s: adb -s {PHONE} shell pm list features"}),
    pytest.param({"held": PHONE}, PHONE, {"reason": None, "form": None, "form_note": FORM_UNKNOWN + "a run holds the phone (pid {pid}), so the "
                                          "listing adds nothing on it"}, marks=pytest.mark.process),
    pytest.param({"held": PHONE}, "emulator-5554", {"form": "phone"}, marks=pytest.mark.process),
], ids=["ready-phone", "avd-emulator", "unauthorized", "offline-tcp", "no-permissions", "recovery-not-booted", "emulator-not-booted",
        "serialno-unknown-unstable", "two-same-serialno-other", "two-same-serialno-phone", "emulator-no-avd", "lost-before-getprop",
        "genymotion-serialno", "genymotion-unknown", "genymotion-blank", "form-tv-from-features", "features-closed", "features-no-service",
        "features-empty", "not-booted-no-form-note", "features-timeout", "phone-held-no-features-call", "other-phone-features-read"])
def test_enumerate(adb, transport, expected):
    knobs, calls = dict(adb), []
    held = knobs.pop("held", None)
    with held_lock(held) if held else nullcontext() as pid:
        rows = attached.enumerate_devices(fake_adb(calls=calls, **knobs))
    [row] = [r for r in rows if r.transport == transport]
    for field, value in expected.items():
        if field == "every_form_note":
            assert [r.form_note for r in rows] == [value] * len(rows)
        elif field == "reason":
            assert (row.reason or "").split(":", 1)[0] == (value or "")
        elif field == "reason_says":
            assert value in row.reason
        elif field in ("note", "form_note") and value:
            assert getattr(row, field).startswith(value.format(pid=pid))
        else:
            assert getattr(row, field) == value, field
    assert held is None or (("-s", transport, *attached.FEATURES) in calls) == (transport != held)
    # once released, the phone's form is read again
    assert held is None or {r.transport: r.form for r in attached.enumerate_devices(fake_adb(**knobs))}[held] == "phone"


@pytest.mark.parametrize("adb, result", [
    (fake_adb(listing="List of devices attached\n\n"), []),
    (lambda *a: subprocess.CompletedProcess(a, 1, "", "cannot connect to daemon at tcp:5038"), (DeviceLost, "^device_lost: adb devices -l: cannot connect")),
    (lambda *a: subprocess.CompletedProcess(a, 1, "", "unexpected"), (DeviceError, "^adb devices -l: unexpected")),
], ids=["nothing-attached", "daemon-dead-device-lost", "odd-listing-failure"])
def test_listing_read(adb, result):
    if isinstance(result, tuple):
        with pytest.raises(result[0], match=result[1]):
            attached.enumerate_devices(adb)
    else:
        assert attached.enumerate_devices(adb) == result


@pytest.mark.parametrize("serial, props, kind", [
    ("emulator-5554", {}, "emulator"),
    ("R58N00000001", {"ro.boot.qemu": "1"}, "emulator"),
    ("R58N00000001", {"ro.kernel.qemu": "1"}, "emulator"),
    ("192.168.56.101:5555", {"ro.hardware": "vbox86"}, "emulator"),
    ("R58N00000001", {"ro.hardware": "ranchu"}, "emulator"),
    ("R58N00000001", {"ro.hardware": "goldfish"}, "emulator"),
    ("R58N00000001", {"ro.hardware": "frankel", "ro.boot.qemu": "0"}, "physical"),
    ("R58N00000001", {}, "physical"),
], ids=["emulator-serial", "boot-qemu", "kernel-qemu", "vbox86-hardware", "ranchu-hardware", "goldfish-hardware", "first-signal-decides-physical",
        "no-signal-physical"])
def test_kind_of(serial, props, kind):
    assert attached.kind_of(serial, props) == kind


@pytest.mark.parametrize("features, form", [
    ("feature:android.hardware.camera\n", "phone"),
    ("feature:android.software.leanback\nfeature:android.hardware.camera\n", "tv"),
    ("feature:android.hardware.type.watch=1\n\nnoise\n", "wear"),
    ("feature:android.hardware.type.automotive\n", "auto"),
    ("feature:android.hardware.type.pc\n", "pc"),
    ("feature:org.chromium.arc\nfeature:android.hardware.type.pc\n", "chromeos"),
], ids=["phone", "tv-first", "wear-version-and-noise-stripped", "auto", "pc", "chromeos-first"])
def test_form(features, form):
    assert attached.form_of(attached.flag_names(features)) == form


@pytest.mark.parametrize("adb, aliases, header, lines", [
    (None, {}, "devices:   0 ready, 0 not ready", []),
    ({}, {"pixel10": PHONE}, "devices:   3 ready, 5 not ready", [
        (2, ["56301AAAA00001", "pixel10", "physical", "phone"]), "  device_unauthorized: R58N00000001 is unauthorized; unlock", "  unstable_id: HT0000000002"]),
    ({"features": {PHONE: failed("error: closed")}}, {}, "devices:   3 ready, 5 not ready", [(2, ["56301AAAA00001", "-", "physical", "-"]),
                                                                                             "  " + FORM_UNKNOWN]),
], ids=["empty", "aliases-reasons-notes", "form-unknown-dash"])
def test_listing_lines(adb, aliases, header, lines):
    shown = attached.listing([] if adb is None else attached.enumerate_devices(fake_adb(**adb)), aliases)
    assert shown[0] == header and (len(shown) == 1 or shown[1].split() == ["key", "alias", "kind", "form", "model", "api", "connection", "state"])
    for line in lines:
        assert shown[line[0]].split()[:4] == line[1] if isinstance(line, tuple) else any(s.startswith(line) for s in shown), shown


READY = attached.DeviceRow(PHONE, PHONE, "device", "physical", "Pixel 10", 37, "usb", "phone")
EMULATOR_ROW = attached.DeviceRow("emulator:cb-api33", "emulator-5554", "device", "emulator", "sdk", 33, "emulator", "phone")
LOCKED = attached.DeviceRow("R58N", "R58N", "unauthorized", connection="usb", reason="device_unauthorized: R58N is unauthorized; unlock it")


@pytest.mark.parametrize("rows, serial, chosen", [
    ([READY, LOCKED], None, (READY, f"device_chosen: {PHONE} (Pixel 10, api 37, physical, phone, adb {PHONE}) by the only ready device; 1 not ready")),
    ([READY, EMULATOR_ROW], "emulator:cb-api33", (EMULATOR_ROW, "by ANDROID_SERIAL")),
    ([READY, EMULATOR_ROW], None, f"several_devices: {PHONE}, emulator-5554; set ANDROID_SERIAL to one"),
    ([READY], "emulator-5554", f"device_not_attached: ANDROID_SERIAL=emulator-5554; attached: {PHONE}"),
    ([LOCKED], None, "device_unauthorized: R58N is unauthorized; unlock it"),
    ([READY, LOCKED], "R58N", "device_unauthorized: R58N is unauthorized; unlock it"),
    ([], None, "no_device: adb lists no device; attach one or start an emulator"),
], ids=["only-ready-says-so", "by-android-serial-key", "several", "not-attached", "unauthorized", "serial-to-unauthorized", "none"])
def test_chosen(rows, serial, chosen, monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ANDROID_ADB_SERVER_PORT", raising=False)
    monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    if isinstance(chosen, str):
        with pytest.raises(DeviceError) as stopped:
            attached.chosen(rows, serial)
        assert str(stopped.value) == chosen
        return
    row = attached.chosen(rows, serial)
    assert row == chosen[0] and chosen[1] in capsys.readouterr().out
    Device(tmp_path, False, False).connect(row)
    assert os.environ["ANDROID_SERIAL"] == row.transport
