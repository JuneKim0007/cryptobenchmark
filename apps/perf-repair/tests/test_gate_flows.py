"""The benchmark gate through the guide, on the fake pipeline and the dry-run gateway: the used set adding what the test set
lacks, a delta between runs, the stop before any model call. No real device or model is exercised."""
import json

import pytest
import yaml
from cryptobench.shared.paths import RunTree
from perfrepair import run_dir as rd
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.document import read_yaml
from perfrepair.guide.command import main as guide
from testkit.compare import Band
from testkit.flows.perf_repair.names import CALLS, GCM, HMAC, SHA
from testkit.flows.perf_repair.steps import Keep
from testkit.flows.perf_repair.targets import target

pytestmark = [pytest.mark.usefixtures("asked_by_model"), pytest.mark.fake_pipeline(select=True)]
GCM_CALL = 'javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")'


@pytest.fixture
def flow(flow, tmp_path, monkeypatch):
    monkeypatch.setitem(CALLS, GCM, GCM_CALL)
    f = flow
    f.filter = True
    (tmp_path / "x.yaml").write_text("schemaVersion: 1\ninclude: [{type: Mac}]\n")
    f.sha, f.gcm, f.hmac = target(f, "sha", SHA), target(f, "gcm", GCM), target(f, "hmac", HMAC)
    return f


def run(flow, *roots, benchmark=None, extra=()):
    path = flow.settings()
    document = yaml.safe_load(path.read_text())
    document["apps"] = {"targets": [str(r) for r in roots], "perfMode": ["latency", "throughput"]}
    document["device"].setdefault("benchmark", {}).update(benchmark or {})
    path.write_text(yaml.safe_dump(document))
    where = () if "--device-results" in extra else flow.where()
    code = guide(["--agent", "dry-run", "--perfrepair-config", str(path), "--on-existing", "resume", *where, *extra])
    captured = flow.capsys.readouterr()
    return code, captured.out.splitlines(), captured.err


def measured(flow):
    return {f"{r['type']}|{r['algorithm']}|{r['provider']}" for r in read_json(RunTree(flow.device).rows)["rows"]}


def coverage(flow):
    return read_yaml(RunTree(flow.device).log.benchmark_coverage)


def deltas(flow):
    return read_yaml(RunTree(flow.device).manifest).get("deltas", [])


def stopped_naming(flow):
    """The last run's not_benchmarked findings: (outcome, the items they name)."""
    return [(e["outcome"], sorted(i for i in (SHA, GCM, HMAC) if i in json.dumps(e)))
            for e in flow.events() if e["event"] == "finding" and e["data"].get("code") == "not_benchmarked"]


class Guided:
    """One guide run over the named targets (the flow's sha, gcm, hmac, or a root a callable makes); its (exit, out, err) kept under name."""

    def __init__(self, *names, name="last", benchmark=None, extra=None):
        self.names, self.name, self.benchmark, self.extra = names, name, benchmark, extra


def rows_now(flow):
    return read_json(RunTree(flow.device).rows)["rows"]


def warn_not_benchmarked(flow, patch):
    path = flow.settings()
    document = yaml.safe_load(path.read_text())
    document["stops"] = {"not_benchmarked": "warn"}
    flow.settings = lambda: path.write_text(yaml.safe_dump(document)) and path


def unfiltered(flow, patch):
    flow.filter = False
    patch.delenv("FAKE_SELECT")


MD5 = "MessageDigest|MD5|Aaa"


def md5_provider(flow, patch):
    patch.setitem(CALLS, MD5, 'java.security.MessageDigest.getInstance("MD5", "Aaa")')
    flow.add_provider()


def md5_target(flow):
    return target(flow, "md5", MD5, ships="g:a:1")


RUNS = Keep("runs", lambda f: f.device_runs())
CALLED = Keep("calls", lambda f: f.calls())

# id, the steps (a Guided run, a change given flow and monkeypatch, or a Keep given flow), the read of (flow, kept), its value
FLOWS = [
    ("a-used-item-outside-the-test-set-is-planned-and-measured", [Guided("sha")],
     lambda f, k: (SHA in measured(f), coverage(f)["items"], {"provider": "Fast", "type": "MessageDigest", "name": "SHA-256"} in read_yaml(
         RunTree(f.device).used_test_set)["include"], "SHA-256" in (f.tmp / "x.yaml").read_text()),
     (True, {SHA: "measured"}, True, False)),
    ("a-grown-used-set-runs-a-delta-not-a-rerun-and-keeps-the-record", [Guided("sha"), RUNS, Keep("rows", rows_now), Guided("sha", "gcm")],
     lambda f, k: (f.device_runs() - k["runs"], f.ended("benchmark")[0], len(deltas(f)), GCM in measured(f),
                   [{r["rowId"]: r for r in rows_now(f)}[r["rowId"]]["session"] for r in k["rows"]],
                   sorted({SHA, GCM} - set(rd.load_device_record(f.device)[0].benchmark["items"])), coverage(f)["attempts"]["used"], f.problems()),
     lambda k: (0, "reused", 1, True, [None] * len(k["rows"]), [], 1, {})),
    ("the-run-after-a-delta-changes-nothing", [Guided("sha"), Guided("sha", "gcm"), Keep("manifest", lambda f: read_yaml(RunTree(f.device).manifest)),
                                               Guided("sha", "gcm")],
     lambda f, k: (read_yaml(RunTree(f.device).manifest), f.ended("inbound")[0]), lambda k: (k["manifest"], "reused")),
    ("the-gate-stopping-makes-no-model-call", [Guided("sha"), CALLED, Guided("sha", "gcm", benchmark={"onGap": "stop"})],
     lambda f, k: (k["last"][0], f.calls() - k["calls"], stopped_naming(f), f.ended("grouping", stage="guide")),
     (1, 0, [("stop", [GCM])], (None, {}))),
    ("device-results-stops-with-the-full-list-and-the-command", [Guided("sha"), CALLED, RUNS, Guided("sha", "gcm", extra="device")],
     lambda f, k: (k["last"][0], f.calls() - k["calls"], f.device_runs() - k["runs"], (f.device / "delta").exists(), stopped_naming(f),
                   "python3 -m perfrepair guide --config" in RunTree(f.device).log.events.read_text(), str(f.device.parent) in RunTree(f.device).log.events.read_text()),
     (1, 0, 0, False, [("stop", [GCM])], True, True)),
    ("a-coded-gap-does-not-stop-the-guide-and-is-listed-as-missing", [Guided("sha"), Guided("sha", "hmac")],
     lambda f, k: (coverage(f)["items"][HMAC], [(m["reason"], m["action"]) for m in read_yaml(RunTree(f.device).log.primitives_missing)["missing"]
                                                if m["provider"] == "Slow" and m["reason"] == "not_benchmarked"], f.ended("grouping", stage="guide")[0]),
     ("refused", [("not_benchmarked", "skipped")], "ok")),
    ("filter-by-apps-off-still-runs-the-gate-on-the-measured-plan", [unfiltered, Guided("sha")],
     lambda f, k: (coverage(f)["point"], coverage(f)["totals"]["usedItems"], coverage(f)["items"]["MessageDigest|SHA-256|Slow"], RunTree(f.device).used.exists()),
     ("grouped", Band(lo=2), "repeats", False)),
    ("stops-not-benchmarked-warn-cannot-fall-through-into-a-delta", [Guided("sha"), RUNS, warn_not_benchmarked,
                                                                     Guided("sha", "gcm", benchmark={"onGap": "stop"})],
     lambda f, k: (k["last"][0], f.device_runs() - k["runs"], (f.device / "delta").exists(), stopped_naming(f)), (1, 0, False, [("stop", [GCM])])),
    ("a-broken-use-grows-the-used-set-by-its-upgrade-targets-and-that-runs-a-delta",
     [md5_provider, Guided("hmac"), RUNS, Keep("sha", lambda f: SHA in measured(f)), Guided("hmac", md5_target)],
     lambda f, k: (k["sha"], {u["item"]: u["via"] for u in read_json(RunTree(f.device).used)["items"] if u["item"] == SHA}, f.device_runs() - k["runs"],
                   len(deltas(f)), SHA in measured(f)), (False, {SHA: "upgrade"}, 0, 1, True)),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_gate_flow(flow, monkeypatch, steps, read, value):
    kept = {}
    for step in steps:
        if isinstance(step, Keep):
            kept[step.name] = step.read(flow)
        elif isinstance(step, Guided):
            roots = [n(flow) if callable(n) else getattr(flow, n) for n in step.names]
            extra = ("--device-results", str(flow.device)) if step.extra == "device" else ()
            kept[step.name] = run(flow, *roots, benchmark=step.benchmark, extra=extra)
        else:
            step(flow, monkeypatch)
    assert read(flow, kept) == (value(kept) if callable(value) else value)
