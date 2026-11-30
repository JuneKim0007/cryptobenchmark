"""perf-repair's stored folders the flow tests start from: the recorded run, grouped by a scripted model, and the recorded benchmark as a
stored device folder the fake pipeline measures deltas of."""
import shutil

import yaml

from cryptobench.shared import paths
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.paths import GroupingTree, RunTree
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from perfrepair.ai.runtime.agent import ScriptedConversations
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.prompt import PromptLibrary
from perfrepair.data_handler.inbound.__main__ import main as inbound
from perfrepair.device.inbound import write_inbound
from perfrepair.grouping.build.stage import build_stage
from perfrepair.grouping.report.checks import report
from perfrepair.screen.catalog import screening_catalog
from testkit.files import yaml_file

RECORDED = paths.code_root() / "apps/perf-repair/tests/fixtures/results/test-api36-00000000"
GATE_FOLDER = "fake-api36-00000000"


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
    shutil.copytree(RECORDED, folder, dirs_exist_ok=True)
    assert inbound(["--device-results", str(folder)]) == 0
    build_stage(RECORDED / "manifest.yaml", folder, screening_catalog(None))
    tree = GroupingTree(folder)
    decide(GroupingKind(tree), charter(PromptLibrary.load()), ScriptedConversations(same_name), tree.root, echo=lambda _: None)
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
    folder = tmp_path / "results" / GATE_FOLDER
    shutil.copytree(RECORDED, folder)
    tree = RunTree(folder)
    edit_yaml(tree.configuration.effective,
              lambda doc: doc["generatedFrom"].update(layers=[{"path": config.name, "sha256": file_digest(config)}]))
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
