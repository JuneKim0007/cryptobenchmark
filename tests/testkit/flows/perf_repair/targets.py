"""apps.targets: the guide over several apps on one device folder, and targets built around one class of calls."""
import shutil

import yaml

from cryptobench.shared.catalogue import groups as group_catalog_file
from perfrepair.app.facts.path_id import path_id
from perfrepair.catalog import signature
from perfrepair.guide.command import main as guide_main
from perfrepair.guide.state import Guide
from perfrepair.guide.targets import run_targets
from testkit.capture import log_records
from testkit.fakes.transport import transport
from testkit.flows.perf_repair.model import LIBRARY, first_candidate, guide_ends, model_calls
from testkit.flows.perf_repair.names import APP, CALLS, LATENCY

INTERCHANGE, LOAD = signature.interchange, group_catalog_file.load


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


def real_catalog(_flow=None):
    """A flow step that undoes asked_by_model: plain assignment, since that fixture's monkeypatch restores these same originals."""
    signature.interchange, group_catalog_file.load = INTERCHANGE, LOAD
    group_catalog_file.group_catalog.cache_clear()


def target(flow, name, *items, ships=""):
    """The fixture app's build files around one class calling only these items; ships: one more dependency it declares."""
    root = flow.tmp / "apps" / name
    shutil.copytree(APP, root, ignore=shutil.ignore_patterns("java", "kotlin"))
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
