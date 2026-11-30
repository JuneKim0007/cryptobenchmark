"""perf-repair's stored folders the flow tests start from: the recorded run, grouped by a scripted model, and the recorded benchmark as a
stored device folder the fake pipeline measures deltas of."""
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

from cryptobench.shared import paths
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.document.document import read_json, read_yaml
from cryptobench.shared.paths import GroupingTree, RunTree
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.prompt import PromptLibrary
from perfrepair.data_handler.inbound.__main__ import main as inbound
from perfrepair.device.gate import GatePolicy, benchmark_gate
from perfrepair.device.inbound import write_inbound
from perfrepair.dto.perf_mode import PerfMode
from perfrepair.dto.used import UsedItem, UsedSet
from perfrepair.grouping.build.stage import build_stage
from perfrepair.grouping.report.checks import report
from perfrepair.screen.catalog import screening_catalog
from testkit.capture import log_records
from testkit.fakes.pipeline import ROOT as FAKE_ROOT
from testkit.fakes.transport import transport
from testkit.files import yaml_file

RECORDED = paths.code_root() / "apps/perf-repair/tests/fixtures/results/test-api36-00000000"
GATE_FOLDER = "fake-api36-00000000"
GCM, GCM_SLOW = "Cipher|AES/GCM/NoPadding|Fast", "Cipher|AES/GCM/NoPadding|Slow"
SHA, SHA_LOST = "MessageDigest|SHA-256|Fast", "MessageDigest|SHA-256|Slow"
TIMING = PerfMode(("latency", "throughput"))


def with_results(folder):
    """folder as a device folder: the recorded benchmark results copied in, since perf-repair writes beside them."""
    shutil.copytree(RECORDED, folder, dirs_exist_ok=True)
    return folder


def ran_with(folder, config):
    """effective.yaml's generatedFrom.layers as :config records a file without layers: the stored benchmark read config as it is now."""
    edit_yaml(RunTree(folder).configuration.effective,
              lambda doc: doc["generatedFrom"].update(layers=[{"path": Path(config).name, "sha256": file_digest(config)}]))


def same_name(task, *_):
    """A grouping model that joins an item to the group holding its name, else opens g-<id>."""
    message = yaml.safe_load(task.text)
    item = message["item"]
    for group in message["groups"]:
        if any(m.startswith(f"{item['name']} @") for m in group["members"]):
            return {"group": group["id"], "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "same"}
    return {"group": "", "newGroup": {"id": f"g-{item['id']}", "description": f"the function {item['name']}"}, "amend": [], "reason": "new"}


def recorded_run(folder):
    """The recorded results inbound, built and grouped by same_name: a device folder every app step reads."""
    with_results(folder)
    assert inbound(["--device-results", str(folder)]) == 0
    build_stage(RECORDED / "manifest.yaml", folder, screening_catalog(None))
    tree = GroupingTree(folder)
    decide(GroupingKind(tree), charter(PromptLibrary.load()), transport(same_name), tree.root, echo=lambda _: None)
    report(GroupingTree(folder))
    return folder


def edit_yaml(path, change):
    """path's document changed in place by change(doc)."""
    doc = read_yaml(path)
    change(doc)
    yaml_file(path, doc)


def gate_device(tmp_path, fake_pipeline):
    """The recorded benchmark as a stored folder, its config beside it; the probe, trial and inventory also hold the lost case's item."""
    fake_pipeline(device_id=GATE_FOLDER)
    yaml_file(tmp_path / "set.yaml", "schemaVersion: 1\ninclude: [{type: Cipher}]\n")
    config = yaml_file(tmp_path / "global.yaml", "schemaVersion: 1\nselection: {testSet: set.yaml}\nproviders: {bundled: []}\n")
    folder = with_results(tmp_path / "results" / GATE_FOLDER)
    tree = RunTree(folder)
    ran_with(folder, config)
    manifest = read_yaml(tree.manifest)
    manifest.update(deviceId=GATE_FOLDER, config=str(config))
    del manifest["retried"]
    yaml_file(tree.manifest, manifest)
    files = manifest["files"]
    edit_yaml(folder / files["probe"], lambda doc: doc["providers"][1]["services"].append(
        {"type": "MessageDigest", "algorithm": "SHA-256", "className": "b.D"}))
    edit_yaml(folder / files["trial"], lambda doc: doc["services"].append(
        {"provider": "Slow", "type": "MessageDigest", "algorithm": "SHA-256", "instantiates": True,
         "defaultRun": {"works": True, "inputSize": 1024}}))
    edit_yaml(folder / files["inventory"], lambda doc: doc["providers"]["Slow"].update(MessageDigest={"SHA-256": {"runs": True}}))
    write_inbound(folder)
    build_stage(tree.manifest, folder, screening_catalog(None), echo=lambda _: None)
    return folder


def used(*items):
    return UsedSet(9, {}, tuple(UsedItem(i, "site", ("a",)) for i in items))


def gate(folder, *items, policy=None, perf=TIMING, on_device=True):
    """The gate over the used items on the fake pipeline: its (coverage, merged) and the lines it said."""
    lines = []
    with log_records("lines", into=lines):
        return benchmark_gate(folder, "used", used(*items), perf, policy or GatePolicy(), on_device, lines.append, FAKE_ROOT), lines


def rewrite(folder, name, change):
    """A stored json file changed in place, the folder's rows read again."""
    doc = json.loads((folder / name).read_text())
    change(doc)
    (folder / name).write_text(json.dumps(doc))
    write_inbound(folder)


def staged_copy(device, tmp_path):
    """The stored folder copied beside it with one case added: a delta's results."""
    staged = tmp_path / "staged" / GATE_FOLDER
    shutil.copytree(device, staged)
    doc = read_json(staged / "benchmark/benchmark.json")
    doc["cases"].append({**doc["cases"][0], "id": "added"})
    (staged / "benchmark/benchmark.json").write_text(json.dumps(doc))
    edit_yaml(staged / "preparation/prepared.yaml", lambda plan: plan["cases"].append({**plan["cases"][0], "id": "added"}))
    return staged


# the guide's flows: perf-repair's own test helpers give the scripted model, the logged calls and the guide's ends
from helpers import LATENCY, LIBRARY, first_candidate, guide_ends, model_calls  # noqa: E402
from cryptobench.shared.document.document import read_json  # noqa: E402
from cryptobench.shared.paths import AppTree, EVENTS  # noqa: E402
from perfrepair.__main__ import main as top  # noqa: E402
from perfrepair.app.facts.path_id import path_id  # noqa: E402
from perfrepair.guide.device_steps import DEVICE_LEVEL  # noqa: E402
from perfrepair.guide.run import run_app, run_sequence  # noqa: E402
from perfrepair.guide.state import Guide  # noqa: E402
from perfrepair.guide.targets import run_targets  # noqa: E402
from perfrepair.validation.dossiers.parse import parse_dossiers  # noqa: E402
from testkit.capture import log_records  # noqa: E402

APP = paths.code_root() / "apps/perf-repair/tests/fixtures/app"


def guide(run_dir, conversations, app=APP, config=None):
    return Guide(run_dir, app, LATENCY, conversations, LIBRARY, config=config, echo=lambda _: None)


def run_steps(g, device):
    """The device-level steps, then the one app g names: the exit and each guide step it ended (step, outcome, stop code)."""
    with log_records("events") as events:
        code = 1 if run_sequence(g, DEVICE_LEVEL) or run_app(g, device) else 0
    return code, guide_ends(events)


def first_option(run_dir, app_root=None):
    """A model that takes each item's first candidate; with app_root it also shifts the unit's file a line, so the edit loses the call."""
    def answer(task, *_):
        doc = read_json(AppTree(run_dir, path_id(app_root or APP)).dossiers)
        unit = next((u for u in parse_dossiers(doc, doc["app"])[0] if u.key == task.item), None)
        if app_root is not None and unit is not None:
            path = app_root / unit.dossiers[0].scope.file
            path.write_text("\n" + path.read_text())
        return first_candidate(task)
    return answer


def guide_from_root(tmp_path):
    """The guide command on the fixture app with no named device folder: its exit and the last run's (stage, step, outcome, code)."""
    settings = tmp_path / "perfrepair.yaml"
    if not settings.exists():
        settings.write_text("{}\n")
        (tmp_path / "global.yaml").write_text("schemaVersion: 1\nproviders: {bundled: []}\n")
    code = top(["guide", "--app", str(APP), "--agent", "dry-run", "--perf-mode", "latency,throughput", "--perfrepair-config", str(settings),
                "--config", str(tmp_path / "global.yaml"), "--results-root", str(tmp_path / "results")])
    events = [json.loads(e) for e in (tmp_path / "results" / GATE_FOLDER / EVENTS).read_text().splitlines()]
    last = [e for e in events if e["run"] == events[-1]["run"]]
    return code, {(e["stage"], e["step"], e["outcome"], e["data"].get("code")) for e in last if e["event"] in ("end", "finding")}


class Targets:
    """The guide over apps.targets on one device folder: copies of the fixture app, the first candidate as the model."""

    def __init__(self, run_dir, tmp_path):
        self.run_dir, self.tmp = run_dir, tmp_path
        self.answer = transport(lambda task, *_: first_candidate(task))

    def app(self, name):
        path = self.tmp / "apps" / name
        if not path.exists():
            shutil.copytree(APP, path)
        return path.resolve()

    def go(self, roots, device=False, reuse=True, conversations=None, app_modes=None):
        """The exit and the run's events."""
        base = Guide(self.run_dir, None, LATENCY, conversations or self.answer, LIBRARY, echo=lambda _: None, app_modes=app_modes or {})
        with log_records("events") as events:
            code = run_targets(base, roots, device, reuse)
        return code, events

    def calls(self, root):
        return model_calls(self.run_dir, "select", path_id(root))


def target_ends(events):
    """Each app's end: its id, outcome and, for a stop, its code."""
    return [(e.app, e.outcome, e.data.get("code") if e.outcome == "stop" else None) for e in events
            if (e.stage, e.step, e.event) == ("guide", "target", "end")]


def step_names(events):
    return [step for step, _, _ in guide_ends(events)]


@dataclass(frozen=True)
class Keep:
    """A flow step that keeps what read(subject) gives under name, for the row's read."""
    name: str
    read: object


# the device stage's flows on Flow (helpers.py): targets made of the fixture app's build files around one class of calls
from helpers import FLOW_APP  # noqa: E402
from cryptobench.shared.catalogue import groups as group_catalog_file  # noqa: E402
from perfrepair.catalog import signature  # noqa: E402
from perfrepair.guide.command import main as guide_main  # noqa: E402

SHA = "MessageDigest|SHA-256|Fast"
HMAC = "Mac|HmacSHA256|Slow"
GCM_FAST = "Cipher|AES/GCM/NoPadding|Fast"
CONSCRYPT = "org.conscrypt:conscrypt-android:2.5.2"
CALLS = {SHA: 'java.security.MessageDigest.getInstance("SHA-256")', HMAC: 'javax.crypto.Mac.getInstance("HmacSHA256")'}
INTERCHANGE, LOAD = signature.interchange, group_catalog_file.load


def real_catalog(monkeypatch):
    """Undo asked_by_model for a flow of what the catalog groups across providers."""
    monkeypatch.setattr(signature, "interchange", INTERCHANGE)
    monkeypatch.setattr(group_catalog_file, "load", LOAD)
    group_catalog_file.group_catalog.cache_clear()


def target(flow, name, *items, ships=""):
    """The fixture app's build files around one class calling only these items; ships: one more dependency it declares."""
    root = flow.tmp / "apps" / name
    shutil.copytree(FLOW_APP, root, ignore=shutil.ignore_patterns("java", "kotlin"))
    # one applicationId per target, else apps.targets merges them
    (root / "src/main/AndroidManifest.xml").write_text(f'<manifest package="demo.{name}" />')
    if ships:
        build = root / "build.gradle"
        build.write_text(build.read_text().replace("dependencies {", f"dependencies {{\n    implementation '{ships}'"))
    body = "\n".join(f"    Object m{n}() throws Exception {{ return {CALLS[q]}; }}" for n, q in enumerate(items))
    (root / "src/main/java/demo").mkdir(parents=True)
    (root / "src/main/java/demo/Uses.java").write_text(f"package demo;\n\nclass Uses {{\n{body}\n}}\n")
    return root


def flow_targets(flow, *roots, device=False):
    """The guide over apps.targets on flow's settings: its device and guide lines."""
    path = flow.settings()
    document = yaml.safe_load(path.read_text())
    document["apps"] = {"targets": [str(r) for r in roots], "perfMode": ["latency", "throughput"]}
    path.write_text(yaml.safe_dump(document))
    guide_main(["--agent", "dry-run", "--perfrepair-config", str(path), *flow.where(), *(("--device",) if device else ())])
    return [line for line in flow.capsys.readouterr().out.splitlines() if line.startswith(("device ", "guide "))]


# the device stage on the fake pipeline: a results root, its config, and probe_device's runs
from helpers import TIMING  # noqa: E402
from perfrepair.device.stage import probe_device  # noqa: E402
from testkit.fakes.pipeline import ROOT as FAKE_RUNNER  # noqa: E402

ALL_RAN = ["probe", "benchmark", "inbound", "screen", "primitives"]


def stage_setup(tmp_path):
    """A results root and the global.yaml the device stage runs with."""
    config = tmp_path / "global.yaml"
    config.write_text("schemaVersion: 1\nselection: {testSet: x.yaml}\nproviders: {bundled: []}\n")
    return tmp_path / "results", config


def stage(root, config, catalog=None, on_device=False, refresh=False, perf=TIMING, **kw):
    """probe_device on the fake pipeline: the folder made and the steps it ran."""
    return probe_device(root, catalog or screening_catalog(None), config, on_device, echo=lambda _: None, benchmark=FAKE_RUNNER, perf=perf,
                        refresh=refresh, **kw)


def pipeline_runs(root):
    log = root / "runs.log"
    return log.read_text().splitlines() if log.is_file() else []
