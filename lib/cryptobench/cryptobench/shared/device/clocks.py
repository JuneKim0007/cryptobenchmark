"""CPU clock state read through adb shell; locked means every online core's floor equals its ceiling."""
import re

from cryptobench.shared.document.document import DocumentKind, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text


READ = ('for c in /sys/devices/system/cpu/cpu[0-9]*; do f=$c/cpufreq; '
        'echo "${c##*/} $(cat $c/online 2>/dev/null || echo 1) $(cat $f/scaling_governor 2>/dev/null || echo -) '
        '$(cat $f/scaling_min_freq 2>/dev/null || echo -) $(cat $f/scaling_max_freq 2>/dev/null || echo -) '
        '$(cat $f/cpuinfo_max_freq 2>/dev/null || echo -)"; done')
CLOCKS_DOC = DocumentKind("clocks", 1)


def parse(text):
    """One entry per cpu<N> line; an unreadable sysfs (the glob left as written) yields none."""
    cores = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) != 6 or not re.fullmatch(r"cpu\d+", fields[0]):
            continue
        name, online, governor, low, high, ceiling = fields
        number = lambda value: int(value) if value.isdigit() else None
        cores.append({"core": name, "index": int(name[3:]), "online": online == "1", "governor": governor,
                      "minKhz": number(low), "maxKhz": number(high), "cpuMaxKhz": number(ceiling)})
    return cores


def locked(snapshots):
    cores = [core for snapshot in snapshots for core in snapshot if core["online"]]
    if not cores or any(core["minKhz"] is None or core["maxKhz"] is None for core in cores):
        return None
    return all(core["minKhz"] == core["maxKhz"] for core in cores)


def read(device):
    return parse(device.shell(READ))


def capped(snapshot):
    """Online cores whose ceiling sits below the hardware maximum, as {core: maxKhz}: a thermal or policy frequency cap."""
    return {c["core"]: c["maxKhz"] for c in snapshot if c["online"] and c["maxKhz"] and c["cpuMaxKhz"] and c["maxKhz"] < c["cpuMaxKhz"]}


def described(ends):
    """A case's {start, end} capped cores as one line: 'start: cpu6 1800000 kHz; end: none'."""
    return "; ".join(f"{end}: " + (", ".join(f"{core} {khz} kHz" for core, khz in cores.items()) or "none") for end, cores in ends.items())


def write(path, before, after, cases=None):
    state = locked([before, after])
    document = {"schemaVersion": CLOCKS_DOC.version, "locked": "unknown" if state is None else state, "before": before, "after": after}
    if cases:
        document["cases"] = cases
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, dump_yaml(document))
    return path


def runtime_locked(paths):
    states = [read_yaml(path)["locked"] for path in paths]
    if any(state == "unknown" for state in states):
        return "unknown"
    return str(all(states)).lower()
