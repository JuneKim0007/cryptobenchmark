"""Which devices adb sees: each transport classified ready or not with its fix, keyed by ro.serialno or emulator:<avd>; an id that cannot be
trusted keeps the transport serial and an unstable_id note."""
from __future__ import annotations

import collections
import dataclasses
import re

from cryptobench.shared.device.adb import call_error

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
    # form_unknown: `pm list features` gave no flags, so form is None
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


def features(listing: str) -> set[str]:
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


def classify(serial: str, state: str, fields: dict[str, str], props: dict[str, str] | None, flags: set[str] | str) -> DeviceRow:
    """One transport as a row; props is its getprop dump, None when adb could not read it; flags its feature flags, or why there are none."""
    base = {"key": serial, "transport": serial, "state": state, "model": fields.get("model", "").replace("_", " ") or None}
    if state != READY:
        code, fix = NOT_READY.get(state, NOT_BOOTED)
        return DeviceRow(**base, connection=connection(serial, fields, None), reason=f"{code}: {serial} is {state}; {fix}")
    if props is None:
        return DeviceRow(**base, connection=connection(serial, fields, None), reason=f"device_offline: {serial} did not answer getprop; {NOT_READY['offline'][1]}")
    kind = kind_of(serial, props)
    sdk = props.get("ro.build.version.sdk", "")
    form, form_note = (None, f"form_unknown: {serial}: {flags}; the form column shows -") if isinstance(flags, str) else (form_of(flags), None)
    row = DeviceRow(**{**base, "model": props.get("ro.product.model") or base["model"]}, kind=kind, sdk=int(sdk) if sdk.isdigit() else None,
                    connection=connection(serial, fields, kind), form=form, form_note=form_note)
    if props.get("sys.boot_completed") != "1":
        return dataclasses.replace(row, form_note=None, reason=f"{NOT_BOOTED[0]}: {serial} has not finished booting; {NOT_BOOTED[1]}")
    if kind == EMULATOR:
        avd = props.get("ro.boot.qemu.avd_name") or props.get("ro.kernel.qemu.avd_name") or ""
        return dataclasses.replace(row, key=f"emulator:{avd}") if avd else unstable(row, "the emulator names no AVD")
    serialno = props.get("ro.serialno", "")
    return dataclasses.replace(row, key=serialno) if serialno not in UNSET else unstable(row, f"ro.serialno is {serialno or 'blank'}")


def unstable(row: DeviceRow, why: str) -> DeviceRow:
    return dataclasses.replace(row, key=row.transport, note=f"unstable_id: {row.transport}: {why}; keyed by its transport serial, never resumed")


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
        props, flags = None, frozenset()
        if state == READY:
            answer = adb("-s", serial, "shell", "getprop")
            props = properties(answer.stdout) if answer.returncode == 0 else None
            if props is not None:
                flags = feature_flags(adb, serial)
        rows.append(classify(serial, state, fields, props, flags))
    return deduplicated(rows)


def feature_flags(adb, serial: str) -> set[str] | str:
    """The flags, or what adb said instead: a failed call, or an answer without one feature: line."""
    arguments = ("-s", serial, *FEATURES)
    answer = adb(*arguments)
    if answer.returncode != 0:
        return str(call_error(arguments, answer))
    return features(answer.stdout) or f"adb {' '.join(arguments)} listed no feature"


COLUMNS = ("key", "alias", "kind", "form", "model", "api", "connection", "state")


def listing(rows: list[DeviceRow], aliases: dict[str, str]) -> list[str]:
    """One table row per transport, then each reason and note as its own coded line."""
    by_key = {key: alias for alias, key in aliases.items()}
    table = [COLUMNS] + [(row.key, by_key.get(row.key, "-"), row.kind or "-", row.form or "-", row.model or "-", str(row.sdk or "-"),
                          row.connection or "-", "ready" if row.ready else row.reason.split(":", 1)[0]) for row in rows]
    widths = [max(len(cells[i]) for cells in table) for i in range(len(COLUMNS))]
    ready = sum(row.ready for row in rows)
    lines = [f"devices:   {ready} ready, {len(rows) - ready} not ready"]
    lines += ["  " + "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip() for cells in table] if rows else []
    lines += [f"  {line}" for row in rows for line in (row.reason, row.note, row.form_note) if line]
    return lines
