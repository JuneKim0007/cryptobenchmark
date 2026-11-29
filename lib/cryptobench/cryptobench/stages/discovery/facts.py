"""Device facts, gathered once after install and probe: what this device can support, for the settings table, and its build versions, for a
resumed run's identity; nothing here decides."""
import zipfile

from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.device import capture as captured, clocks
from cryptobench.shared.device.adb import PACKAGE
from cryptobench.shared import paths
from cryptobench.shared.document.document import DocumentKind
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text

NATIVE_LIBRARY = "libaffinity.so"
APK = paths.repo().apk
# read by Facts.kt (timed)
FACTS_DOC = DocumentKind("facts", 1)


def rooted(device):
    return "uid=0" in device.run("shell", "timeout 5 su -c id", check=False).stdout


def installed_abi(device):
    dump = device.run("shell", f"pm dump {PACKAGE} | grep -m1 primaryCpuAbi", check=False).stdout
    abi = dump.split("=", 1)[1].strip() if "=" in dump else ""
    return abi if abi and abi != "null" else device.shell("getprop ro.product.cpu.abi").strip()


def pinning(apk, abi):
    """None when the release APK is absent: unknown, never a false no_pinning."""
    if not apk.is_file():
        process_log.coded(f"pinning_unknown: {apk} absent; facts.yaml records pinning null")
        return None
    with zipfile.ZipFile(apk) as archive:
        return f"lib/{abi}/{NATIVE_LIBRARY}" in archive.namelist()


def collect(device, capture, build):
    sdk = captured.read_runtime(capture).get("sdkInt")
    return {
        "schemaVersion": FACTS_DOC.version,
        "os": {"sdkInt": int(sdk) if str(sdk).isdigit() else None},
        "rooted": rooted(device),
        "cpu": {"cores": [{"core": c["index"], "online": c["online"], "maxKhz": c["cpuMaxKhz"]} for c in clocks.read(device)]},
        "pinning": pinning(APK, installed_abi(device)),
        "build": build,
    }


def gather(device, discovery, capture, build):
    path = paths.Discovery(discovery).facts
    return write_text(path, dump_yaml(collect(device, capture, build)))
