"""The recorded run as a device folder: its results copied in, inbound, built and grouped by a scripted model."""
import shutil
from pathlib import Path

from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.paths import GroupingTree, RunTree
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.data_handler.inbound.__main__ import main as inbound
from perfrepair.grouping.build.stage import build_stage
from perfrepair.grouping.report.checks import report
from perfrepair.screen.catalog import screening_catalog
from testkit.fakes.transport import transport
from testkit.flows.perf_repair.model import LIBRARY, same_name
from testkit.flows.perf_repair.names import RECORDED
from testkit.flows.perf_repair.steps import edit_yaml


def with_results(folder):
    """folder as a device folder: the recorded benchmark results copied in, since perf-repair writes beside them."""
    shutil.copytree(RECORDED, folder, dirs_exist_ok=True)
    return folder


def ran_with(folder, config):
    """effective.yaml's generatedFrom.layers as :config records a file without layers: the stored benchmark read config as it is now."""
    edit_yaml(RunTree(folder).configuration.effective,
              lambda doc: doc["generatedFrom"].update(layers=[{"path": Path(config).name, "sha256": file_digest(config)}]))


def recorded_run(folder):
    """The recorded results inbound, built and grouped by same_name: a device folder every app step reads."""
    with_results(folder)
    assert inbound(["--device-results", str(folder)]) == 0
    build_stage(RECORDED / "manifest.yaml", folder, screening_catalog(None))
    tree = GroupingTree(folder)
    decide(GroupingKind(tree), charter(LIBRARY), transport(same_name), tree.root, echo=lambda _: None)
    report(GroupingTree(folder))
    return folder
