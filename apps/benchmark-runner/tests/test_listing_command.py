"""pipeline.py --devices and --check-session end to end against a fake adb: routed before any config, aliases from the user's devices.yaml,
a session's plan with its skips and notices, nothing written; each failure one coded line and its exit."""
import os
import pathlib
import subprocess
import sys

import pytest

pytestmark = pytest.mark.process

PIPELINE = pathlib.Path(__file__).resolve().parents[1] / "pipeline.py"
FAKE_ADB = """#!/bin/sh
if [ "$1" = devices ]; then printf 'List of devices attached\\nemulator-5554  device product:p model:m device:d transport_id:1\\nR58N1  unauthorized usb:1-2 transport_id:2\\n'; exit 0; fi
if [ "$4" = pm ]; then printf 'feature:android.hardware.camera\\n'; exit 0; fi
printf '[ro.kernel.qemu]: [1]\\n[ro.boot.qemu.avd_name]: [cb-api33]\\n[ro.build.version.sdk]: [33]\\n[sys.boot_completed]: [1]\\n'
"""
PLAN = ("schemaVersion: 1\nname: tiers\ndevices: {emulators: true}\nhost: {benchmark: true}\n"
        "defaults: {config: global.yaml, suites: [tier1.yaml, tier2.yaml]}\ntargets:\n  R58N1: {}\n  host: {order: 0}\n")
NOTHING = "schemaVersion: 1\ndevices: {select: listed}\ndefaults: {config: global.yaml, suites: [tier1.yaml]}\n"


def coded(lines, label):
    """(code, first word after it) of each `<label> <code>: <subject>` line."""
    found = [line[len(label):].strip().split(": ")[:2] for line in lines if line.startswith(label)]
    return {(code, subject.split()[0]) for code, subject in found}


@pytest.mark.parametrize("argv, adb, devices, session, exit, check", [
    (["--devices"], True, "schemaVersion: 1\naliases: {api33: 'emulator:cb-api33'}\n", None, 0,
     lambda out, err: out[0] == "devices:   1 ready, 1 not ready" and out[2].split()[:4] == ["emulator:cb-api33", "api33", "emulator", "phone"]
     and out[-1].startswith("  device_unauthorized: R58N1 ")),
    (["--devices"], False, None, None, 69, lambda out, err: err[-1].startswith("error: missing_dependency: ") and err[-1].endswith(": set ANDROID_HOME")),
    (["--devices"], True, "schemaVersion: 1\naliases: {a: X, b: X}\n", None, 1, lambda out, err: err[-1].startswith("error: duplicate_alias:")),
    (["--check-session", "{folder}/session.yaml", "--results", "{folder}/results"], True, None, PLAN, 0,
     lambda out, err: {line.split()[2] for line in out if line.startswith("order 0:")} == {"emulator:cb-api33", "host"}
     and coded(out, "notice:") >= {("parallel_unavailable", "order"), ("host_shares_group", "order"), ("suppress_errors_by_kind", "emulator:cb-api33")}
     and coded(out, "skipped:") == {("R58N1", "device_unauthorized")}),
    (["--check-session", "{folder}/session.yaml", "--results", "{folder}/results"], True, None, NOTHING, 1,
     lambda out, err: ("host_benchmark_not_set", "host.benchmark") in coded(out, "notice:") and err == ["error: nothing_to_measure: no device target "
                                                                                                    "is ready or resolved; host.benchmark is false"]),
], ids=["devices-before-any-config-with-aliases", "devices-without-adb-69", "devices-bad-alias-file-1", "check-session-plan-writes-nothing",
        "check-session-nothing-to-measure-1"])
def test_listing_command(argv, adb, devices, session, exit, check, tmp_path):
    tools = tmp_path / "sdk/platform-tools"
    tools.mkdir(parents=True)
    if adb:
        (tools / "adb").write_text(FAKE_ADB)
        (tools / "adb").chmod(0o755)
    if devices is not None:
        (tmp_path / ".config/cryptobench").mkdir(parents=True)
        (tmp_path / ".config/cryptobench/devices.yaml").write_text(devices)
    if session is not None:
        for name in ("global.yaml", "tier1.yaml", "tier2.yaml"):
            (tmp_path / name).write_text("schemaVersion: 1\n")
        (tmp_path / "session.yaml").write_text(session)
    env = {**os.environ, "HOME": str(tmp_path), "ANDROID_HOME": str(tmp_path / "sdk"), "CRYPTOBENCH_CONFIG": str(tmp_path / "absent.yaml")}
    before = sorted(tmp_path.rglob("*"))
    done = subprocess.run([sys.executable, str(PIPELINE), *(a.format(folder=tmp_path) for a in argv)], env=env, capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == exit, done.stderr
    assert check(done.stdout.splitlines(), done.stderr.splitlines()), (done.stdout, done.stderr)
    # a failed run keeps its early log in the user's log folder (HOME is tmp_path here), nothing else
    assert sorted(p for p in tmp_path.rglob("*") if "Library" not in p.relative_to(tmp_path).parts) == before
