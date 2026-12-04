"""The phases over perf-repair's fake pipeline: real guide children with the dry-run gateway, no JVM, no phone, no model."""
import json
import os
import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.stop import outcome_file
from cryptobench.shared.stop.ending import FAILED, Ending
from facade import phases
from testkit.capture import log_records
from testkit.fakes.pipeline import ROOT as FAKE_ROOT

ROOT = paths.code_root()
from facade.index import read_index

FIXTURES = ROOT / "apps/perf-repair/tests/fixtures"
APP = FIXTURES / "app"
DEVICE = "fake-api36-00000000"


@pytest.fixture
def index(tmp_path):
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / "global.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nproviders: {bundled: []}\n")
    (tmp_path / "p.yaml").write_text(yaml.safe_dump({"aiGateway": {"use": "dry-run"}, "apps": {"targets": [str(APP)], "perfMode": ["latency", "throughput"]}}))
    (tmp_path / "s.yaml").write_text("schemaVersion: 1\nresults: r\nrun: {id: one}\ncrypto: {config: global.yaml}\nllm: {config: p.yaml}\n")
    return read_index(tmp_path / "s.yaml")


def runs(index):
    log = index.results / "runs.log"
    return log.read_text().splitlines() if log.is_file() else []


def verdicts(found):
    """The facade's phase verdicts, without its phase_started and took: lines."""
    return [line for line in found if ": phase_started: " not in line and not line.startswith("took:")]


def lookups_point_nowhere(patch, tmp_path):
    patch.setenv("CRYPTOBENCH_CONFIG", "/no/such/global.yaml")
    patch.setenv("PERFREPAIR_CONFIG", "/no/such/perfrepair.yaml")
    decoy = tmp_path / "home/.config/cryptobench/global.yaml"
    decoy.parent.mkdir(parents=True)
    decoy.write_text("schemaVersion: 1\nselection: {testSet: nope.yaml}\n")
    patch.setenv("HOME", str(decoy.parents[2]))


def phases_run(index, settings):
    with log_records("lines") as found:
        code = phases.run_phases(index, settings, root=FAKE_ROOT)
    return SimpleNamespace(code=code, lines=list(found), verdicts=verdicts(found), stdout="")


def crypto_child(index, _settings):
    """The first phase alone, as the facade starts it: the guide child on the crypto flags."""
    outcome, settings = index.results.parent / "o.json", index.results.parent / "t.json"
    settings.write_text("{}")
    flags = [*phases.common_flags(index, settings, outcome), *phases.crypto_flags(index)]
    done = subprocess.run([sys.executable, "-m", "perfrepair", "guide", *flags], env=phases.phase_env(index, FAKE_ROOT), check=False,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return SimpleNamespace(code=done.returncode, stderr=done.stderr, stdout=done.stdout, outcome=json.loads(outcome.read_text()))


def both_phases(index, out):
    device = index.results / DEVICE
    # every pipeline call names crypto.config or a file the guide derived from it inside the device folder
    configs = [pathlib.Path(line.split()[1]) for line in runs(index)]
    record = json.loads((device / "runs/run_one.json").read_text())
    return (out.code, out.verdicts[:2], configs[0] == index.crypto_config, all(c.is_relative_to(device) for c in configs[1:]),
            [line.split(": ")[0] for line in out.lines if ": phase_started: guide " in line],
            # a probe, then the benchmark: the guided phase adds no line
            len(runs(index)), sum("--bench" in line for line in runs(index)), record["settings"], record["id"], (device / "grouping/groups.json").is_file())


def crypto_failed(index, out):
    first = out.verdicts[0]
    return (out.code, first.startswith("facade crypto: crypto_failed: ") and "exit=1" in first, out.verdicts[1:])


def crypto_alone(index, out):
    device = index.results / DEVICE
    return (out.code, out.outcome, (device / "rows.json").is_file(), (device / "grouping/items.json").is_file(),
            (device / "grouping/groups.json").exists(), sum("--bench" in line for line in runs(index)),
            "guide grouping" in out.stdout, "guide targets" in out.stdout)


ROUTES = {"phases": phases_run, "crypto-child": crypto_child}

# id, route, settings, the fake pipeline's knobs, lookups pointing nowhere, the read of (index, outcome), its value (a callable of index)
FLOWS = [
    ("both-phases-run-the-benchmark-once-the-second-on-the-first-s-folder", "phases", {"tree": [{"key": "settings"}]}, {}, True, both_phases,
     lambda index: (1, [f"facade crypto: crypto_ok: device {index.results / DEVICE}, run one", "facade guided: guided_stopped: no_replacement exit=1"],
                    True, True, ["facade crypto", "facade guided"], 2, 1, {"tree": [{"key": "settings"}]}, "one", True)),
    ("a-first-phase-failure-stops-the-second", "phases", {}, {"interrupt": True}, False, crypto_failed,
     lambda _index: (1, True, ["facade guided: guided_not_run: the crypto phase failed"])),
    ("the-first-phase-alone-calls-no-model-and-measures-once", "crypto-child", {}, {}, False, crypto_alone,
     lambda index: (0, {"schemaVersion": 1, "exit": 0, "code": None, "detail": "", "device": str(index.results / DEVICE), "run": "one", "deviceDone": True},
                    True, True, False, 1, False, False)),
]


@pytest.mark.process
@pytest.mark.parametrize("route, settings, knobs, nowhere, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_facade_flow(index, monkeypatch, fake_pipeline, tmp_path, route, settings, knobs, nowhere, read, value):
    fake_pipeline(**knobs)
    if nowhere:
        lookups_point_nowhere(monkeypatch, tmp_path)
    out = ROUTES[route](index, settings)
    assert read(index, out) == value(index), getattr(out, "stderr", "")


FAKE_GUIDE = """import json, pathlib, sys
folder, phase = pathlib.Path(sys.argv[0]).parent, "crypto" if "--stop-after-device" in sys.argv else "guided"
written = folder / f"{phase}.outcome.json"
if written.is_file():
    pathlib.Path(sys.argv[sys.argv.index("--outcome") + 1]).write_bytes(written.read_bytes())
sys.exit(json.loads((folder / "plan.json").read_text())[phase])
"""


def scripted(patch, folder, crypto, guided):
    """Each phase's guide child a script: its exit and the --outcome it writes, (exit, code, deviceDone), no file when deviceDone is None,
    a file of before the schema when it is "old"."""
    guide, device = folder / "guide", folder / "device"
    device.mkdir()
    guide.write_text(f"#!{sys.executable}\n{FAKE_GUIDE}")
    guide.chmod(0o755)
    for phase, (code, stop, done) in (("crypto", crypto), ("guided", guided)):
        if done == "old":
            (folder / f"{phase}.outcome.json").write_text(json.dumps({"exit": code, "code": stop}))
        elif done is not None:
            outcome_file.write(folder / f"{phase}.outcome.json", Ending(FAILED, stop, exit=code), {"device": str(device), "run": "one", "deviceDone": done})
    (folder / "plan.json").write_text(json.dumps({"crypto": crypto[0], "guided": guided[0]}))
    patch.setattr(phases, "sys", SimpleNamespace(executable=str(guide)))


GUIDED_RUNS = "crypto_failed: bug exit=70; the device stage is done, so guided runs"
STAGE_FAILED = "facade guided: guided_not_run: the crypto phase failed"
CRYPTO_OK = "crypto_ok: device <device>, run one"
# id, the crypto child's (exit, code, deviceDone), the guided child's -> the facade's exit, its verdicts after `facade crypto: `
AFTER_A_BUG = [
    ("a-persistent-detect-bug", (70, "bug", True), (70, "bug", True), (70, [GUIDED_RUNS, "facade guided: guided_stopped: bug exit=70"])),
    ("a-one-time-detect-bug", (70, "bug", True), (0, None, True), (70, [GUIDED_RUNS, "facade guided: guided_ok: the guide's summary is in <device>"])),
    ("a-detect-bug-then-a-coded-stop", (70, "bug", True), (1, "no_options", True), (70, [GUIDED_RUNS, "facade guided: guided_stopped: no_options exit=1"])),
    ("a-detect-bug-then-an-interrupt", (70, "bug", True), (130, "interrupted", True), (130, [GUIDED_RUNS, "facade guided: guided_stopped: interrupted exit=130"])),
    ("a-device-step-bug", (70, "bug", False), (0, None, True), (70, ["crypto_failed: bug exit=70", STAGE_FAILED])),
    ("a-detect-bug-then-a-sigterm-in-an-app", (70, "bug", True), (143, "interrupted", True), (143, [GUIDED_RUNS, "facade guided: guided_stopped: interrupted exit=143"])),
    ("a-crypto-child-that-wrote-no-file", (0, None, None), (0, None, True), (1, ["crypto_failed: no_code exit=1", STAGE_FAILED])),
    ("a-guided-child-that-wrote-no-file", (0, None, True), (0, None, None), (1, [CRYPTO_OK, "facade guided: guided_stopped: no_code exit=1"])),
    ("a-crypto-file-of-before-the-schema-from-a-child-a-sigterm-ended", (143, "interrupted", "old"), (0, None, True), (
        143, ["crypto_failed: interrupted exit=143: missing_field: crypto.json: schemaVersion", STAGE_FAILED])),
    ("a-crypto-file-of-before-the-schema-from-a-child-that-exited-70", (70, "bug", "old"), (0, None, True), (
        70, ["crypto_failed: bug exit=70: missing_field: crypto.json: schemaVersion", STAGE_FAILED])),
    ("a-guided-file-of-before-the-schema-from-a-child-that-exited-0", (0, None, True), (0, None, "old"), (
        65, [CRYPTO_OK, "facade guided: guided_stopped: missing_field: guided.json: schemaVersion"])),
    ("a-guided-file-of-before-the-schema-from-a-child-a-sigterm-ended", (0, None, True), (143, "interrupted", "old"), (
        143, [CRYPTO_OK, "facade guided: guided_stopped: interrupted exit=143: missing_field: guided.json: schemaVersion"])),
]


@pytest.mark.process
@pytest.mark.parametrize("crypto, guided, value", [pytest.param(*row[1:], id=row[0]) for row in AFTER_A_BUG])
def test_the_phases_after_a_crypto_bug(index, monkeypatch, tmp_path, crypto, guided, value):
    scripted(monkeypatch, tmp_path, crypto, guided)
    out = phases_run(index, {})
    said = [line.removeprefix("facade crypto: ").replace(str(tmp_path / "device"), "<device>") for line in out.verdicts]
    assert (out.code, said) == value


def test_the_child_cannot_be_decided_by_a_lookup(index, monkeypatch):
    monkeypatch.setenv("CRYPTOBENCH_CONFIG", "/no/such/global.yaml")
    monkeypatch.setenv("PERFREPAIR_CONFIG", "/no/such/perfrepair.yaml")
    env = phases.phase_env(index, ROOT)
    assert "CRYPTOBENCH_CONFIG" not in env and env["PERFREPAIR_CONFIG"] == str(index.llm_config)
    assert env["CRYPTOBENCH_ROOT"] == str(ROOT)
    flags = phases.common_flags(index, "s.json", "o.json")
    assert flags[:4] == ["--perfrepair-config", str(index.llm_config), "--config", str(index.crypto_config)]


@pytest.mark.process
@pytest.mark.parametrize("hidden, module", [("sys.modules['yaml'] = None; importlib.util.find_spec = lambda name: None", "yaml"),
                                            ("sys.modules['cryptobench'] = None", "cryptobench")])
def test_the_facade_reports_a_missing_dependency_friendly(hidden, module):
    probe = f"import importlib.util, sys; {hidden}; import runpy; runpy.run_path(sys.argv[1], run_name='__main__')"
    path = os.pathsep.join(str(ROOT / folder) for folder in ("apps/cli", "lib/cryptobench"))
    done = subprocess.run([sys.executable, "-c", probe, str(ROOT / "apps/cli/facade.py"), "--settings", "x"], capture_output=True, text=True,
                          env={"PYTHONPATH": path}, check=False)
    assert done.returncode == 1 and done.stderr.strip() == f"error: missing_dependency: {module}; pip install -r requirements.txt"
