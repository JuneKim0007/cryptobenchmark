"""The guide on the recorded run with the scripted model: the device-level steps and one app, or the whole command."""
import json

from cryptobench.shared.document.document import read_json
from cryptobench.shared.paths import EVENTS, AppTree
from perfrepair.__main__ import main as top
from perfrepair.app.facts.path_id import path_id
from perfrepair.guide.device_steps import DEVICE_LEVEL
from perfrepair.guide.run import run_app, run_sequence
from perfrepair.guide.state import Guide
from perfrepair.validation.dossiers.parse import parse_dossiers
from testkit.capture import log_records
from testkit.flows.perf_repair.model import LIBRARY, first_candidate, guide_ends
from testkit.flows.perf_repair.names import APP, FOLDER, LATENCY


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
    return code, {(e["stage"], e["step"], e["outcome"], e["data"].get("code")) for e in last_run(tmp_path / "results" / FOLDER)
                  if e["event"] in ("end", "finding")}


def last_run(device):
    """The last run's events of a device folder's events.jsonl."""
    events = [json.loads(e) for e in (device / EVENTS).read_text().splitlines()]
    return [e for e in events if e["run"] == events[-1]["run"]]
