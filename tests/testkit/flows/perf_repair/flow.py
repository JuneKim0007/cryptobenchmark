"""The guide command across runs on the fake pipeline: one results root, its global.yaml and perfrepair.yaml, read back per run."""
import yaml

from cryptobench.shared.paths import GroupingTree
from perfrepair.check.run import validate_run
from perfrepair.guide.command import main as guide
from perfrepair.screen.catalog import screening_catalog
from testkit.flows.perf_repair.guide import last_run
from testkit.flows.perf_repair.model import model_calls
from testkit.flows.perf_repair.names import APP, FOLDER
from testkit.flows.perf_repair.stage import pipeline_runs, stage_setup

BUNDLED_FIRST = "bundled: [{artifact: 'g:a:1', create: g.Aaa, alias: Aaa}]"


def stage_lines(out):
    """The device and guide lines of a command's stdout."""
    return [line for line in out.splitlines() if line.startswith(("device ", "guide "))]


class Flow:
    def __init__(self, tmp_path, capsys, monkeypatch):
        self.tmp, self.capsys, self.monkeypatch = tmp_path, capsys, monkeypatch
        self.root, self.global_yaml = stage_setup(tmp_path)
        self.device = self.root / FOLDER
        self.paths = GroupingTree(self.device)
        self.grouping = {}
        self.filter = False
        self.bundled = {}
        self.stops = {}

    def settings(self, text=None):
        path = self.tmp / "perfrepair.yaml"
        document = {"device": {"grouping": self.grouping, "filterByApps": self.filter, "bundled": self.bundled},
                    "apps": {"perfMode": ["latency", "throughput"]}, "stops": self.stops}
        path.write_text(text if text is not None else yaml.safe_dump(document))
        return path

    def where(self):
        return ["--results-root", str(self.root), "--config", str(self.global_yaml)]

    def run(self, text=None):
        guide(["--app", str(APP), "--agent", "dry-run", "--perfrepair-config", str(self.settings(text)), *self.where()])
        return stage_lines(self.capsys.readouterr().out)

    def calls(self):
        return model_calls(self.device, "grouping")

    def device_runs(self):
        return len(pipeline_runs(self.root))

    def add_provider(self):
        self.global_yaml.write_text(self.global_yaml.read_text().replace("bundled: []", BUNDLED_FIRST))

    def remove_provider(self):
        self.global_yaml.write_text(self.global_yaml.read_text().replace(BUNDLED_FIRST, "bundled: []"))

    def events(self):
        return last_run(self.device)

    def ended(self, step, stage="device"):
        """A step's outcome and counts in the last run."""
        last = [e for e in self.events() if (e["stage"], e["step"], e["event"]) == (stage, step, "end")]
        return (last[-1]["outcome"], last[-1]["data"].get("counts", {})) if last else (None, {})

    def found(self, code):
        """The last run's findings of a code: step, outcome and items."""
        return [(e["step"], e["outcome"], e["data"].get("items")) for e in self.events()
                if e["event"] == "finding" and e["data"].get("code") == code]

    def problems(self):
        out = validate_run(self.device, screening_catalog(None))
        return {k: v for k, v in out.items() if v}
