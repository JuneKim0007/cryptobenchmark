"""The recorded benchmark as a stored device folder the fake pipeline measures deltas of, and the benchmark gate over it."""
import json
import shutil

from cryptobench.shared.document.document import read_json, read_yaml
from cryptobench.shared.paths import RunTree
from perfrepair.device.gate import GatePolicy, benchmark_gate
from perfrepair.device.inbound import write_inbound
from perfrepair.dto.used import UsedItem, UsedSet
from perfrepair.grouping.build.stage import build_stage
from perfrepair.screen.catalog import screening_catalog
from testkit.capture import log_records
from testkit.fakes.pipeline import ROOT as FAKE_ROOT
from testkit.files import yaml_file
from testkit.flows.perf_repair.names import FOLDER, TIMING
from testkit.flows.perf_repair.recorded import ran_with, with_results
from testkit.flows.perf_repair.steps import edit_yaml


def gate_device(tmp_path, fake_pipeline):
    """The recorded benchmark as a stored folder, its config beside it; the probe, trial and inventory also hold the lost case's item."""
    fake_pipeline(device_id=FOLDER)
    yaml_file(tmp_path / "set.yaml", "schemaVersion: 1\ninclude: [{type: Cipher}]\n")
    config = yaml_file(tmp_path / "global.yaml", "schemaVersion: 1\nselection: {testSet: set.yaml}\nproviders: {bundled: []}\n")
    folder = with_results(tmp_path / "results" / FOLDER)
    tree = RunTree(folder)
    ran_with(folder, config)
    manifest = read_yaml(tree.manifest)
    manifest.update(deviceId=FOLDER, config=str(config))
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
    staged = tmp_path / "staged" / FOLDER
    shutil.copytree(device, staged)
    doc = read_json(staged / "benchmark/benchmark.json")
    doc["cases"].append({**doc["cases"][0], "id": "added"})
    (staged / "benchmark/benchmark.json").write_text(json.dumps(doc))
    edit_yaml(staged / "preparation/prepared.yaml", lambda plan: plan["cases"].append({**plan["cases"][0], "id": "added"}))
    return staged
