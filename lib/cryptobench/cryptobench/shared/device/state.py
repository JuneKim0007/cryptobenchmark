"""The phone's and the host's state around a run: every check read and recorded; a check is judged only when the run's own deviceState
names it (judge is the one place that decides it); the repo holds no threshold and no default."""
from __future__ import annotations

import shutil
from pathlib import Path

from cryptobench.shared.device import captures
from cryptobench.shared.device.adb import PACKAGE, DeviceError
from cryptobench.shared.log.crypto_log import process_log

REFUSE, WARN, RECORD = "refuse", "warn", "record"
ENABLED, DISABLED = "enabled", "disabled"
BEFORE, AFTER = "before", "after"
GB = 1024 * 1024
FULL = 5
# the one adb shell read; each field key=value on its own line
READ = ("echo airplane=$(settings get global airplane_mode_on); b=$(dumpsys battery); "
        "echo level=$(echo \"$b\" | grep -m1 '^  level:' | tr -dc 0-9); echo status=$(echo \"$b\" | grep -m1 '^  status:' | tr -dc 0-9); "
        "echo ac=$(echo \"$b\" | grep -m1 'AC powered' | tr -d ' ' | cut -d: -f2); "
        "echo brightness=$(settings get system screen_brightness); echo brightnessmode=$(settings get system screen_brightness_mode); "
        "echo stayon=$(settings get global stay_on_while_plugged_in); echo screen=$(dumpsys power | grep -m1 -o 'mWakefulness=[A-Za-z]*' | cut -d= -f2); "
        f"echo busy=$(pidof {PACKAGE}); echo freekb=$(df -k /data | tail -1 | tr -s ' ' | cut -d' ' -f4); "
        "echo traces=$(perfetto --query 2>/dev/null | grep -m1 'Tracing sessions' | sed 's/.*started: \\([0-9]*\\).*/\\1/')")


def _flag(text):
    return {"1": ENABLED, "true": ENABLED, "0": DISABLED, "false": DISABLED}.get(text)


def _number(text):
    return int(text) if text and text.isdigit() else None


# check -> (its rule's value key, its code when violated, the reading from the shell fields)
CHECKS = {
    "airplane": ("want", "airplane_mode_off", lambda f: _flag(f.get("airplane"))),
    "acPower": ("want", "ac_power_off", lambda f: _flag(f.get("ac"))),
    "battery": ("minPercent", "battery_low", lambda f: None if _number(f.get("level")) is None else
                {"level": _number(f["level"]), "full": _number(f.get("status")) == FULL}),
    "brightness": ("value", "brightness_not_set", lambda f: _number(f.get("brightness"))),
    "adaptiveBrightness": ("want", "adaptive_brightness_on", lambda f: _flag(f.get("brightnessmode"))),
    "stayAwake": ("want", "stay_awake_off", lambda f: None if _number(f.get("stayon")) is None else ENABLED if _number(f["stayon"]) else DISABLED),
    "screen": ("want", "screen_off", lambda f: {"Awake": "awake", "Asleep": "asleep", "Dozing": "asleep", "Dreaming": "asleep"}.get(f.get("screen"))),
    "phoneFree": ("minGb", "phone_storage_low", lambda f: None if _number(f.get("freekb")) is None else round(_number(f["freekb"]) / GB, 1)),
    "hostFree": ("minGb", "host_storage_low", lambda f: f.get("hostFree")),
    "perfetto": ("max", "perfetto_sessions_started", lambda f: _number(f.get("traces"))),
    "appRunning": ("want", "app_running", lambda f: None if "busy" not in f else ENABLED if f["busy"] else DISABLED),
}
PHONE = tuple(key for key in CHECKS if key != "hostFree")


def fields(output):
    return {key: value.strip() for key, _, value in (line.partition("=") for line in output.splitlines()) if key}


def host_free(root):
    """Free GB on the disk that holds root, or its nearest existing parent while root does not exist yet."""
    path = Path(root).resolve()
    while not path.exists():
        path = path.parent
    return round(shutil.disk_usage(path).free / (GB * 1024), 1)


def read(device, root, stop):
    """Every check's reading, None where it is unknown; stop (before the run): its own stale captures and its app are stopped first, so
    they are not read; after the run it only reads."""
    found = {}
    if device:
        if stop:
            captures.stale_stopped(device)
            device.force_stop()
        found = fields(device.shell(READ))
    found["hostFree"] = host_free(root)
    return {key: CHECKS[key][2](found) for key in (CHECKS if device else ("hostFree",))}


def violated(key, rule, reading):
    """Whether reading breaks rule; a reading None never does."""
    value_key = CHECKS[key][0]
    want = rule.get(value_key)
    if reading is None or want is None:
        return False
    if key == "battery":
        return not reading["full"] and reading["level"] < want
    if value_key == "minGb":
        return reading < want
    if value_key == "max":
        return reading > want
    return reading != want


def judge(snapshot, rules, when):
    """One device_state line; each unknown reading a configured check needs is device_state_unknown; each violated check its code: a
    refuse before the run is the failure (the first in table order), after it a warning, as is every warn."""
    process_log.coded(f"device_state: {when}: " + ", ".join(f"{key} {shown(value)}" for key, value in snapshot.items()))
    refused = None
    for key, value in snapshot.items():
        rule = rules.get(key) or {}
        action = rule.get("action", RECORD)
        if action == RECORD:
            continue
        if value is None:
            process_log.coded(f"device_state_unknown: {when}: {key}: no reading")
            continue
        if not violated(key, rule, value):
            continue
        line = f"{CHECKS[key][1]}: {when}: {key} {shown(value)}, the run's deviceState.{key} asks {CHECKS[key][0]} {rule.get(CHECKS[key][0])}"
        if action == REFUSE and when == BEFORE:
            refused = refused or line
        else:
            process_log.coded(line)
    if refused:
        raise DeviceError(refused)


def shown(value):
    if isinstance(value, dict):
        return f"{value['level']}%" + (" full" if value["full"] else "")
    return "unknown" if value is None else str(value)


def checked(device, root, rules, when, energy_source=None, into=None):
    """The snapshot a manifest keeps: the readings and the run's rules, in into before it is judged, so a refused run's partial manifest
    holds it; after the run a failed read (a lost device or another) is device_state_unknown and the data stays."""
    try:
        snapshot = read(device, root, when == BEFORE)
    except DeviceError as error:
        if when == BEFORE:
            raise
        process_log.coded(f"device_state_unknown: {AFTER}: {error}")
        return {}
    record = {when: snapshot, "rules": rules, **({"energySource": energy_source} if energy_source else {})}
    if into is not None:
        into.update(record)
    judge(snapshot, rules, when)
    return record
