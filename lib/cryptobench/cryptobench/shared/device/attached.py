"""Which devices adb sees: each transport classified ready or not with its fix, keyed by emulator:<avd> or ro.serialno; an id that cannot be
trusted keeps the transport serial and an unstable_id note."""
from __future__ import annotations

import collections
import dataclasses
import os
import re

from cryptobench.shared import paths

from cryptobench.shared.device import aliases
from cryptobench.shared.device.adb import Device, DeviceError, call_error
from cryptobench.shared.device.timeouts import StepTimeout
from cryptobench.shared.process.lock import DeviceLock
from cryptobench.shared.log import stdout
from cryptobench.shared.log.crypto_log import process_log

READY = "device"
PHYSICAL, EMULATOR = "physical", "emulator"
# adb's state word -> (code, fix); a state not listed is not booted into Android
NOT_READY = {
    "unauthorized": ("device_unauthorized", "unlock the device and accept its USB debugging prompt"),
    "authorizing": ("device_unauthorized", "unlock the device and accept its USB debugging prompt"),
    "offline": ("device_offline", "replug it or run adb reconnect; an emulator still booting comes online by itself"),
    "connecting": ("device_offline", "replug it or run adb reconnect; an emulator still booting comes online by itself"),
    "no permissions": ("device_no_permissions", "add a udev rule for its USB vendor id and put the user in plugdev, then replug"),
}
NOT_BOOTED = ("device_not_booted", "boot it into Android and wait for the home screen")
GETPROP = re.compile(r"^\[([^\]]+)\]: \[(.*)\]$")
FIELD = re.compile(r"^([a-z_]+):(\S*)$")
TCP = re.compile(r"^[\w.-]+:\d+$|\._adb-tls-connect\._tcp")
UNSET = ("", "unknown")
SERIAL = "serial"
# (source, value, kind): the first match decides, physical when none does; the serial matches by prefix, a property exactly
KIND_SIGNALS = (
    (SERIAL, "emulator-", EMULATOR),
    ("ro.boot.qemu", "1", EMULATOR),
    ("ro.kernel.qemu", "1", EMULATOR),
    ("ro.hardware", "ranchu", EMULATOR),
    ("ro.hardware", "goldfish", EMULATOR),
    ("ro.hardware", "vbox86", EMULATOR),
)
PHONE = "phone"
# (`pm list features` flag, form): the first declared decides, phone when none is; a label, never a selection rule
FORMS = (
    ("org.chromium.arc", "chromeos"),
    ("android.software.leanback", "tv"),
    ("android.hardware.type.watch", "wear"),
    ("android.hardware.type.automotive", "auto"),
    ("android.hardware.type.pc", "pc"),
)
FEATURES = ("shell", "pm", "list", "features")


@dataclasses.dataclass(frozen=True)
class Features:
    flags: frozenset[str] = frozenset()
    # why the flags were not read; the row's form is then None with a form_unknown note
    unread: str | None = None


NOT_READ = Features(unread="the transport is not ready")


@dataclasses.dataclass(frozen=True)
class DeviceRow:
    key: str
    transport: str
    state: str
    kind: str | None = None
    model: str | None = None
    sdk: int | None = None
    connection: str | None = None
    form: str | None = None
    # the coded line that keeps it from running, with its fix; None: ready
    reason: str | None = None
    # unstable_id: the key is the transport serial, so nothing resumes on it
    note: str | None = None
    # form_unknown: `pm list features` was not read, so form is None
    form_note: str | None = None

    @property
    def ready(self) -> bool:
        return self.reason is None


def transports(listing: str) -> list[tuple[str, str, dict[str, str]]]:
    """(serial, state, fields) per line of `adb devices -l`; adb's own messages and the header are skipped."""
    found = []
    for line in listing.splitlines():
        if not line.strip() or line.startswith(("*", "List of devices")):
            continue
        serial, _, rest = line.strip().partition(" ") if "\t" not in line else line.strip().partition("\t")
        rest = rest.strip()
        state = "no permissions" if rest.startswith("no permissions") else rest.split(" ", 1)[0]
        fields = dict(m.groups() for m in map(FIELD.match, rest.split()) if m)
        found.append((serial, state, fields))
    return found


def properties(getprop: str) -> dict[str, str]:
    return dict(m.groups() for m in map(GETPROP.match, getprop.splitlines()) if m)


def flag_names(listing: str) -> set[str]:
    return {line.strip().removeprefix("feature:").split("=", 1)[0] for line in listing.splitlines() if line.strip().startswith("feature:")}


def form_of(flags: set[str]) -> str:
    return next((form for flag, form in FORMS if flag in flags), PHONE)


def kind_of(serial: str, props: dict[str, str]) -> str:
    matched = (kind for source, value, kind in KIND_SIGNALS if (serial.startswith(value) if source == SERIAL else props.get(source) == value))
    return next(matched, PHYSICAL)


def connection(serial: str, fields: dict[str, str], kind: str | None) -> str:
    if (kind or kind_of(serial, {})) == EMULATOR:
        return EMULATOR
    if TCP.search(serial):
        return "tcp"
    return "usb" if "usb" in fields else "unknown"


def classify(serial: str, state: str, fields: dict[str, str], props: dict[str, str] | None, features: Features) -> DeviceRow:
    """One transport as a row; props is its getprop dump, None when adb could not read it."""
    base = {"key": serial, "transport": serial, "state": state, "model": fields.get("model", "").replace("_", " ") or None}
    if state != READY:
        code, fix = NOT_READY.get(state, NOT_BOOTED)
        return DeviceRow(**base, connection=connection(serial, fields, None), reason=f"{code}: {serial} is {state}; {fix}")
    if props is None:
        return DeviceRow(**base, connection=connection(serial, fields, None), reason=f"device_offline: {serial} did not answer getprop; {NOT_READY['offline'][1]}")
    kind = kind_of(serial, props)
    sdk = props.get("ro.build.version.sdk", "")
    form, form_note = (form_of(features.flags), None) if features.unread is None else \
        (None, f"form_unknown: {serial}: {features.unread}; the form column shows -")
    row = DeviceRow(**{**base, "model": props.get("ro.product.model") or base["model"]}, kind=kind, sdk=int(sdk) if sdk.isdigit() else None,
                    connection=connection(serial, fields, kind), form=form, form_note=form_note)
    if props.get("sys.boot_completed") != "1":
        return dataclasses.replace(row, form_note=None, reason=f"{NOT_BOOTED[0]}: {serial} has not finished booting; {NOT_BOOTED[1]}")
    avd = (props.get("ro.boot.qemu.avd_name") or props.get("ro.kernel.qemu.avd_name")) if kind == EMULATOR else None
    if avd:
        return dataclasses.replace(row, key=f"emulator:{avd}")
    serialno = props.get("ro.serialno", "")
    if serialno not in UNSET:
        return dataclasses.replace(row, key=serialno)
    return unstable(row, ("the emulator names no AVD and " if kind == EMULATOR else "") + f"ro.serialno is {serialno or 'blank'}")


def unstable(row: DeviceRow, why: str) -> DeviceRow:
    return dataclasses.replace(row, key=row.transport, note=f"unstable_id: {row.transport}: {why}; keyed by its transport serial")


def deduplicated(rows: list[DeviceRow]) -> list[DeviceRow]:
    """Two ready transports with one key: neither key can be trusted."""
    counts = collections.Counter(row.key for row in rows if row.ready and row.note is None)
    return [unstable(row, f"{row.key} names {counts[row.key]} devices") if row.ready and row.note is None and counts[row.key] > 1 else row
            for row in rows]


def enumerate_devices(adb) -> list[DeviceRow]:
    """adb(*arguments) returns a finished process; a transport lost between the listing and its getprop is offline, after it only form_unknown."""
    listed = adb("devices", "-l")
    if listed.returncode != 0:
        raise call_error(("devices", "-l"), listed)
    rows = []
    for serial, state, fields in transports(listed.stdout):
        props, features = None, NOT_READ
        if state == READY:
            try:
                answer = adb("-s", serial, "shell", "getprop", step="state")
            except StepTimeout:
                answer = None
            props = properties(answer.stdout) if answer is not None and answer.returncode == 0 else None
            if props is not None:
                features = feature_flags(adb, serial)
        rows.append(classify(serial, state, fields, props, features))
    return deduplicated(rows)



def attached() -> tuple[list[DeviceRow], dict[str, str]]:
    """The devices adb lists, classified, and the user's aliases for them."""
    adb = Device(paths.repo().gradle_root, False, False)
    adb.require_adb()
    return enumerate_devices(adb.raw), aliases.read(paths.user_devices())


def feature_flags(adb, serial: str) -> Features:
    """The flags, or why not: a run holds the phone (nothing more runs on it), the call failed or ran past its ceiling, or it listed none."""
    holder = DeviceLock.holder(paths.phone_lock(serial))
    if holder:
        return Features(unread=f"a run holds the phone (pid {holder}), so the listing adds nothing on it")
    arguments = ("-s", serial, *FEATURES)
    try:
        answer = adb(*arguments, step="features")
    except StepTimeout as error:
        return Features(unread=str(error))
    if answer.returncode != 0:
        return Features(unread=str(call_error(arguments, answer)))
    flags = flag_names(answer.stdout)
    return Features(frozenset(flags)) if flags else Features(unread=f"adb {' '.join(arguments)} listed no feature")


COLUMNS = ("key", "alias", "kind", "form", "model", "api", "connection", "state")


def chosen(rows: list[DeviceRow], serial: str | None) -> DeviceRow:
    """The row a run measures, ANDROID_SERIAL's or the one ready row, and its device_chosen line; refused with the row's reason and fix,
    several_devices, device_not_attached or no_device."""
    ready = [row for row in rows if row.ready]
    if serial:
        row = next((row for row in rows if serial in (row.transport, row.key)), None)
        if row is None:
            raise DeviceError(f"device_not_attached: ANDROID_SERIAL={serial}; attached: {', '.join(r.transport for r in rows) or 'none'}")
        if not row.ready:
            raise DeviceError(row.reason)
        how = "ANDROID_SERIAL"
    elif len(ready) == 1:
        row, how = ready[0], "the only ready device"
    elif ready:
        raise DeviceError(f"several_devices: {', '.join(r.transport for r in ready)}; set ANDROID_SERIAL to one")
    elif rows:
        raise DeviceError(rows[0].reason)
    else:
        raise DeviceError("no_device: adb lists no device; attach one or start an emulator")
    port = os.environ.get("ANDROID_ADB_SERVER_PORT")
    fields = [row.model or "-", f"api {row.sdk}", row.kind or "-", row.form or "form unknown", f"adb {row.transport}"] + ([f"server port {port}"] if port else [])
    others = len(rows) - len(ready)
    process_log.coded(f"device_chosen: {row.key} ({', '.join(fields)}) by {how}" + (f"; {others} not ready" if others else ""))
    return row


def connected(device) -> DeviceRow:
    """A device run's start: adb present, its transport chosen from the listing, then pinned by Device.connect."""
    device.require_adb()
    row = chosen(enumerate_devices(device.raw), os.environ.get("ANDROID_SERIAL"))
    device.connect(row)
    return row


def listing(rows: list[DeviceRow], aliases: dict[str, str]) -> list[str]:
    """One table row per transport, then each reason and note as its own coded line."""
    by_key = {key: alias for alias, key in aliases.items()}
    table = [COLUMNS] + [(row.key, by_key.get(row.key, "-"), row.kind or "-", row.form or "-", row.model or "-", str(row.sdk or "-"),
                          row.connection or "-", "ready" if row.ready else row.reason.split(":", 1)[0]) for row in rows]
    widths = [max(len(cells[i]) for cells in table) for i in range(len(COLUMNS))]
    ready = sum(row.ready for row in rows)
    lines = [stdout.line(stdout.label("devices"), f"{ready} ready, {len(rows) - ready} not ready")]
    lines += ["  " + "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip() for cells in table] if rows else []
    lines += [f"  {line}" for row in rows for line in (row.reason, row.note, row.form_note) if line]
    return lines
