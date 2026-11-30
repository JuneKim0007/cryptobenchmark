"""What discovery reads off a device for facts.yaml and the probe store's key: build versions, root, ABI and pinning; an unknown is null
with one coded line naming its key."""
import zipfile

import pytest

from cryptobench.stages.discovery import build_versions, facts
from testkit.fakes.device import ScriptedShell

LISTING = """<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<apex-info-list>
<apex-info moduleName="com.android.conscrypt" modulePath="/system/apex/com.google.android.conscrypt.apex" versionCode="351010000" isFactory="true" isActive="false"/>
<apex-info moduleName="com.android.conscrypt" modulePath="/data/apex/active/com.google.android.conscrypt@360910000.apex" versionCode="360910000" isFactory="false" isActive="true"/>
<apex-info moduleName="com.android.art" modulePath="/system/apex/com.google.android.art.apex" versionCode="361011000" isFactory="true" isActive="true"/>
<apex-info moduleName="com.android.tzdata" versionCode="9" isActive="true"/>
</apex-info-list>
"""
PATCH, LIST, PM = (f"shell getprop {build_versions.SECURITY_PATCH}", f"shell cat {build_versions.paths.DeviceDirs.APEX_INFO}",
                   f"shell {build_versions.PM_APEX}")
ANDROID_10 = "package:com.android.tzdata versionCode:290000000\npackage:com.android.conscrypt versionCode:291900000\npackage:com.android.runtime.release versionCode:290000000\n"


def apk(tmp_path, *abis):
    path = tmp_path / "app.apk"
    with zipfile.ZipFile(path, "w") as archive:
        for abi in abis:
            archive.writestr(f"lib/{abi}/{facts.NATIVE_LIBRARY}", b"")
    return path


# id, run answers (argv prefix -> stdout or (code, stdout)), the read, its value, the lines it prints (the tmp folder as {t})
ROWS = [
    ("apex-active-and-patch", {PATCH: "2026-10-05\n", LIST: LISTING}, lambda d, _t: build_versions.read(d, 36),
     {"securityPatch": "2026-10-05", "apex": {"com.android.conscrypt": 360910000, "com.android.art": 361011000}}, []),
    ("module-lacking-null-silent", {LIST: LISTING.replace("com.android.art", "com.android.runtime")},
     lambda d, _t: build_versions.apex(d, 36)["com.android.art"], None, []),
    ("unreadable-list-empty-patch-coded", {PATCH: "\n", LIST: (1, ""), PM: (1, "")}, lambda d, _t: build_versions.read(d, 36),
     {"securityPatch": None, "apex": None}, [f"warning: facts_unknown: build.securityPatch: getprop {build_versions.SECURITY_PATCH} printed nothing; facts.yaml records null",
      f"warning: facts_unknown: build.apex: neither {build_versions.paths.DeviceDirs.APEX_INFO} nor '{build_versions.PM_APEX}' names an active module; "
      "facts.yaml records null"]),
    ("pm-fallback-android10", {PATCH: "2020-02-05\n", LIST: (1, ""), PM: ANDROID_10}, lambda d, _t: build_versions.read(d, 29),
     {"securityPatch": "2020-02-05", "apex": {"com.android.conscrypt": 291900000, "com.android.art": None}}, []),
    ("list-beats-pm", {LIST: LISTING, PM: "package:com.android.conscrypt versionCode:1\n"},
     lambda d, _t: build_versions.apex(d, 36)["com.android.conscrypt"], 360910000, []),
    ("below-29-absent", {PATCH: "2018-08-05\n"}, lambda d, _t: build_versions.read(d, 28),
     {"securityPatch": "2018-08-05", "apex": {"com.android.conscrypt": None, "com.android.art": None}}, []),
    ("pinning-abi", {}, lambda _d, t: [facts.pinning(apk(t, "arm64-v8a"), abi) for abi in ("arm64-v8a", "x86_64")], [True, False], []),
    ("pinning-unknown-coded", {}, lambda _d, t: facts.pinning(t / "missing.apk", "arm64-v8a"), None, ["notice: pinning_unknown: {t}/missing.apk absent; facts.yaml records pinning null"]),
    ("rooted-uid0", {"shell timeout 5 su -c id": "uid=0(root) gid=0(root)"}, lambda d, _t: facts.rooted(d), True, []),
    ("not-rooted", {"shell timeout 5 su -c id": "/system/bin/sh: su: inaccessible or not found"}, lambda d, _t: facts.rooted(d), False, []),
    ("abi-fallback", {}, lambda d, _t: facts.installed_abi(d), "arm64-v8a", []),
]


@pytest.mark.parametrize("runs, read, value, coded", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_device_fact(tmp_path, capsys, runs, read, value, coded):
    device = ScriptedShell({"getprop ro.product.cpu.abi": "arm64-v8a\n"}, runs=runs)
    assert read(device, tmp_path) == value
    assert capsys.readouterr().out.splitlines() == [line.replace("{t}", str(tmp_path)) for line in coded]
