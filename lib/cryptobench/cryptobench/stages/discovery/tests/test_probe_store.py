"""--discovery verify on a fake device: the first build probes and stores its capture+trial, the same build reuses them unchanged with the
device's older pair removed, and any change or unreadable key part probes again, saying why."""
import itertools
import logging
import os
import types

import pytest
import yaml

from cryptobench.stages.discovery import build_versions, discover
from cryptobench.stages.discovery.probe import store as probe_store
from cryptobench.shared.log.emit import LOGGER
from cryptobench.shared.log.tiers import IMPORTANT, TIER_ATTR
from testkit.fakes.device import RUNTIME
from testkit.fakes.gradle import fake_gradle
from testkit.files import yaml_file

APEX = '<apex-info moduleName="com.android.conscrypt" versionCode="2" isActive="true"/><apex-info moduleName="com.android.art" versionCode="1" isActive="true"/>'


class Device:
    """install, the probe (a new stamp each time), the build reads and the plan directory, logged."""
    files = "/sdcard/plan"

    def __init__(self, apex=APEX, plan_directory=True, installed="/data/app/~~a1==/pkg-b2==", fingerprint="f/p:17/X/1", sdk=36, packages=""):
        self.apex, self.plan_directory, self.installed, self.fingerprint, self.sdk = apex, plan_directory, installed, fingerprint, sdk
        self.packages = packages
        self.log, self.stamps = [], (f"20260101T00000{n}Z" for n in itertools.count())

    def install(self, _properties):
        self.log.append("install")

    def probe(self, discovery):
        stamp = next(self.stamps)
        self.log.append(f"probe {stamp}")
        for kind, document in (("probe", {"schemaVersion": 1, "runtime": RUNTIME, "providers": []}), ("trial", {"schemaVersion": 1}),
                               ("requirements", {"schemaVersion": 1})):
            yaml_file(discovery / f"{kind}_{stamp}.yaml", document)

    def identity(self):
        return {"sdkInt": self.sdk, "model": "m", "fingerprint": self.fingerprint}

    def run(self, *arguments, check=True):
        command = arguments[1]
        if command.startswith("pm path "):
            out = "".join(f"package:{self.installed}/{command.split()[-1]}/{apk}\n" for apk in ("base.apk", "split_config.arm64_v8a.apk"))
        elif command.startswith("sha256sum "):
            out = f"{'ab' * 32}  {command.split()[-1]}\n"
        elif command == f"getprop {build_versions.SECURITY_PATCH}":
            out = "2026-11-05\n"
        elif command == f"cat {build_versions.paths.DeviceDirs.APEX_INFO}":
            out = self.apex
        elif command == build_versions.PM_APEX:
            out = self.packages
        elif command.startswith("ls -d "):
            return types.SimpleNamespace(returncode=0 if self.plan_directory else 1, stdout="", stderr="")
        else:
            raise AssertionError(command)
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    def shell(self, command):
        assert command.startswith(f"rm -f {self.files}/probe_*.yaml {self.files}/trial_*.yaml {self.files}/requirements_*.yaml"), command
        self.log.append("forget captures")
        return ""


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(discover, "probe", lambda device, discovery, _waits, _arguments: device.probe(discovery))
    monkeypatch.setattr(discover.facts, "gather", lambda _device, discovery, _capture, _build: discovery / "facts.yaml")
    monkeypatch.setattr(discover.bundled, "check_effective", lambda *_arguments: None)

    def configure(_arguments):
        configured = tmp_path / "results" / "configuration"
        configured.mkdir(parents=True, exist_ok=True)
        (configured / "effective.yaml").write_text("schemaVersion: 1\nproviders: {}\n")
        return [str(configured / "effective.yaml")]
    fake_gradle(monkeypatch, ConfigureKt=configure)
    options = types.SimpleNamespace(discovery="verify", probe_store=str(tmp_path / "store"), stacktrace=False, stream=False, reconnect_wait_minutes=None,
                                    reconnect_poll_seconds=None)

    def once(device):
        results = tmp_path / "results"
        discover.discover_in_place(options, tmp_path / "global.yaml", device, results, [])
        return sorted(p.name for p in (results / "discovery").glob("probe_*.yaml"))
    return once


REUSED, PROBED = ["install", "forget captures"], ["install", "probe 20260101T000000Z"]
ART = APEX.replace('versionCode="1"', 'versionCode="5"')
ANDROID_10 = "package:com.android.conscrypt versionCode:291900000\npackage:com.android.runtime.release versionCode:290000000\n"


def first_lines(path):
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:len(lines) // 2]))


def damaged(prefix, damage):
    def before(store):
        entry = next(store.iterdir())
        target = next(entry.glob(f"{prefix}*.yaml"))
        damage(target)
        return {"entry": entry.name, "damaged": target.name}
    return before


def aged(store, n):
    newest = max(store.glob("*/key.yaml"), key=lambda f: f.stat().st_mtime_ns)
    os.utime(newest, (n, n))
    return {}


def reused_unchanged(tmp_path, _records, _words):
    [entry] = (tmp_path / "store").iterdir()
    assert sorted(p.name for p in entry.iterdir()) == ["key.yaml", "probe_20260101T000000Z.yaml", "requirements_20260101T000000Z.yaml",
                                                       "trial_20260101T000000Z.yaml"]
    assert (tmp_path / "results/discovery/probe_20260101T000000Z.yaml").read_bytes() == (entry / "probe_20260101T000000Z.yaml").read_bytes()


def kept_in_the_log_files(_tmp_path, records, _words):
    assert any("differs in device.apex" in r.getMessage() and getattr(r, TIER_ATTR) == IMPORTANT for r in records)


def replaced_in_place(tmp_path, _records, words):
    assert [p.name for p in (tmp_path / "store").iterdir()] == [words["entry"]]


DAMAGES = [("truncated-capture", "probe", first_lines), ("truncated-trial", "trial", first_lines),
           ("empty-file", "requirements", lambda path: path.write_text("")), ("missing-file", "trial", lambda path: path.unlink()),
           ("key-without-digests", "key", lambda path: yaml_file(path, yaml.safe_load(path.read_text())["key"]))]
DAMAGED = "notice: probe_store_damaged: full probe: stored entry {entry} is damaged: {damaged}\n"

# id, runs as (Device knobs, a store change before the run: its words for said), each run's device log, said as (run, text, times;
# None at least once), a check on (tmp_path, log records, the words)
ROWS = [
    ("same-build-reuses", [({}, None), ({}, lambda store: {"entry": next(store.iterdir())})], [PROBED, REUSED],
     [(0, "notice: probe_store_miss: full probe: no stored capture for key ", None), (0, "no stored entry for fingerprint f/p:17/X/1", None),
      (1, "notice: probe_store_reused: reused {entry}/probe_20260101T000000Z.yaml: key {entry.name} matches", None)],
     reused_unchanged),
    ("changed-apex", [({}, None), ({"apex": APEX.replace('versionCode="2"', 'versionCode="3"')}, None)], [PROBED, PROBED],
     [(1, "of this fingerprint differs in device.apex.com.android.conscrypt\n", None)], kept_in_the_log_files),
    ("nested-fields-newest-entry", [({}, None), ({"apex": ART}, lambda store: aged(store, 0)), ({"fingerprint": "f/p:17/Y/2"}, lambda store: aged(store, 1)),
                                    ({"apex": ART.replace('versionCode="2"', 'versionCode="3"')}, lambda store: aged(store, 2))],
     [PROBED] * 4, [(2, "; no stored entry for fingerprint f/p:17/Y/2\n", None), (3, "of this fingerprint differs in device.apex.com.android.conscrypt\n", 1)], None),
    ("no-apex", [({}, None), ({"apex": ""}, None)], [PROBED, PROBED], [(1, "the key is incomplete: device: no apex versionCode listed", None)], None),
    ("no-plan-dir", [({}, None), ({"plan_directory": False}, None)], [PROBED, PROBED], [(1, "but the device has no plan directory", None)], None),
    *((f"damaged-{name}", [({}, None), ({}, damaged(prefix, damage)), ({}, None)], [PROBED, PROBED, REUSED], [(1, DAMAGED, None)], replaced_in_place)
      for name, prefix, damage in DAMAGES),
    ("sdk26-complete", [({"apex": "", "sdk": 26}, None)] * 2, [PROBED, REUSED], [(0, "incomplete", 0), (1, "incomplete", 0)], None),
    ("android10-pm-completes", [({"apex": "", "sdk": 29, "packages": ANDROID_10}, None)] * 2, [PROBED, REUSED],
     [(run, text, 0) for run in (0, 1) for text in ("incomplete", "facts_unknown: build.apex")], None),
    ("unreadable-apex-warned-once", [({"apex": ""}, None)], [PROBED], [(0, "facts_unknown: build.apex", 1)], None),
]


@pytest.mark.parametrize("runs, logs, said, check", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_probe_store_decision(run, tmp_path, capsys, caplog, runs, logs, said, check):
    outs, words = [], {}
    with caplog.at_level(logging.DEBUG, logger=LOGGER.name):
        for knobs, before in runs:
            words |= before(tmp_path / "store") if before else {}
            device = Device(**knobs)
            assert run(device) == ["probe_20260101T000000Z.yaml"]
            outs.append((device.log, capsys.readouterr().out))
    assert [log for log, _ in outs] == logs
    for at, text, times in said:
        found = outs[at][1].count(text.format(**words))
        assert found >= 1 if times is None else found == times, (at, text)
    if check:
        check(tmp_path, caplog.records, words)


def test_two_installs_of_the_same_build_differing_only_in_their_random_folders_give_one_key():
    one, other = Device(installed="/data/app/~~Xq3Zw==/pkg-Yt7=="), Device(installed="/data/app/~~Lm0Rr==/pkg-Pa9==")
    build = {"securityPatch": "2026-11-05", "apex": {"com.android.conscrypt": 2, "com.android.art": 1}}
    first, second = probe_store.key(one, [], build), probe_store.key(other, [], build)
    assert first == second and first[1] is None
    assert sorted(first[0]["apk"][probe_store.PACKAGE]) == ["base.apk", "split_config.arm64_v8a.apk"]
