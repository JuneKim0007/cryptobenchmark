"""The guide's pair check across runs on the fake pipeline: pass, fail, could not run, reuse; no model, no device."""
import pytest
import yaml
from testkit.flows.perf_repair.names import APP

from cryptobench.shared.document.document import read_json
from cryptobench.shared.paths import AppTree, RunTree
from perfrepair.app.facts.path_id import path_id
from perfrepair.device.interop import check_pairs
from perfrepair.dto.interop import failed_pairs
from perfrepair.grouping import interop_plan
from perfrepair.guide.command import main as guide
from testkit.capture import log_records
from testkit.compare import Band
from testkit.flows.perf_repair.steps import Keep


def oracle_runs(f):
    """Pairs per oracle run."""
    log = f.root / "interop.log"
    return [int(n) for n in log.read_text().splitlines()] if log.is_file() else []


def offered(f):
    return [o for d in read_json(AppTree(f.device, path_id(APP)).dossiers)["dossiers"] for o in d["options"]]


def no_options(f):
    return {n["reason"] for n in read_json(AppTree(f.device, path_id(APP)).dossiers)["noOptions"]}


def coded(events, code):
    return [e.detail for e in events if e.data.get("code") == code]


def run(f, patch):
    f.run()


def knob(value):
    return lambda f, patch: patch.setenv("FAKE_INTEROP", value)


def edit_yaml_of(*names, change):
    def edit(f, patch):
        for name in names:
            path = getattr(f.paths, name)
            doc = yaml.safe_load(path.read_text())
            change(doc)
            path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return edit


def hold_back(f, patch):
    held = frozenset(next(g for g in read_json(f.paths.groups)["groups"] if len(g["runnable"]) > 1)["runnable"][:2])
    patch.setattr(interop_plan, "_across", lambda _, a, b: {a, b} == held)


def named_folder(f, patch):
    guide(["--app", str(APP), "--agent", "dry-run", "--perfrepair-config", str(f.settings()), *f.where(), "--stop-after-device", "--device"])
    f.capsys.readouterr()


def guided_named(f, patch):
    guide(["--app", str(APP), "--agent", "dry-run", "--perfrepair-config", str(f.settings()), "--device-results", str(f.device)])


PAIRS = Keep("pairs", lambda f: oracle_runs(f)[0])
STAMPS = Keep("stamps", lambda f: (f.paths.interop.stat().st_mtime_ns, RunTree(f.device).manifest.stat().st_mtime_ns))
ANOTHER_SETUP = edit_yaml_of("interop", change=lambda d: d.update(setup={"deviceId": "another"}))

# id, the steps (a change of the flow given monkeypatch, or a Keep), the read of (flow, kept, the events), its value (a callable takes kept)
FLOWS = [
    ("every-pair-passing-reaches-the-options-as-pass", [run],
     lambda f, k, ev: (oracle_runs(f)[0], read_json(f.paths.groups)["interop"]["status"], {o["interop"] for o in offered(f)}, f.problems()),
     (Band(lo=1), "checked", {"pass"}, {})),
    ("a-failed-pair-is-out-of-the-options-before-the-model", [knob("fail:Fast"), run],
     lambda f, k, ev: (len(failed_pairs(read_json(f.paths.groups))), [o["item"] for o in offered(f) if o["item"].endswith("|Fast")],
                       sorted(no_options(f)), f.problems()), (1, [], ["interop_failed", "no_alternative", "not_on_device", "unresolved"], {})),
    ("a-pair-the-oracle-could-not-decide-is-a-coded-line-and-stays-labelled", [knob("not_checkable:Fast"), run],
     lambda f, k, ev: (len(coded(ev, "interop_unverified")), [d for d in coded(ev, "interop_unverified") if ": not_checkable: " not in d],
                       {o["interop"] for o in offered(f)}, f.problems()), (1, [], {"not_checkable"}, {})),
    ("an-unchanged-rerun-runs-no-oracle-and-writes-nothing", [run, PAIRS, STAMPS, run],
     lambda f, k, ev: (oracle_runs(f), f.ended("inbound")[0], f.ended("screen")[0],
                       (f.paths.interop.stat().st_mtime_ns, RunTree(f.device).manifest.stat().st_mtime_ns)),
     lambda k: ([k["pairs"]], "reused", "reused", k["stamps"])),
    ("another-setup-runs-the-check-again", [run, lambda f, p: f.add_provider(), run], lambda f, k, ev: (len(oracle_runs(f)), f.problems()), (2, {})),
    ("only-a-pair-with-no-verdict-runs-and-the-others-are-kept",
     [run, PAIRS, edit_yaml_of("interop", "interop_plan", change=lambda d: d.update(pairs=d["pairs"][1:])), run],
     lambda f, k, ev: (oracle_runs(f), f.problems()), lambda k: ([k["pairs"], 1], {})),
    ("a-verdict-at-another-key-size-runs-again", [run, PAIRS, edit_yaml_of("interop", change=lambda d: d["pairs"][0].update(keySize=1)), run],
     lambda f, k, ev: oracle_runs(f), lambda k: [k["pairs"], 1]),
    ("a-named-folder-runs-no-oracle-and-says-so-in-one-coded-line", [named_folder, guided_named],
     lambda f, k, ev: (oracle_runs(f), [e["data"]["code"] for e in f.events() if e["data"].get("code") == "interop_unverified"],
                       read_json(f.paths.groups)["interop"]["status"]), ([], ["interop_unverified"], "not_run")),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_interop_flow(flow, monkeypatch, steps, read, value):
    kept = {}
    with log_records("events") as events:
        for step in steps:
            if isinstance(step, Keep):
                kept[step.name] = step.read(flow)
            else:
                step(flow, monkeypatch)
    assert read(flow, kept, events) == (value(kept) if callable(value) else value)


# id, the change before check_pairs (given flow and monkeypatch), on a device, the read of the check, its value
CHECKS = [
    ("a-pair-the-plan-holds-back-counts-among-the-pairs-and-reads-not-checkable", hold_back, True,
     lambda done, f: (done.planned - len(done.results), sum(r.result == "not_checkable" for r in done.results)), (0, 1)),
    ("verdicts-of-another-setup-do-not-stay-when-the-check-cannot-run", ANOTHER_SETUP, False,
     lambda done, f: (done.pending - done.planned, done.planned, len(oracle_runs(f)), oracle_runs(f)[-1] - done.planned,
                      read_json(f.paths.groups)["interop"]["status"]), (0, Band(lo=1), 1, 0, "not_run")),
]


@pytest.mark.parametrize("change, device, read, value", [pytest.param(*row[1:], id=row[0]) for row in CHECKS])
def test_check_pairs(flow, monkeypatch, change, device, read, value):
    flow.run()
    change(flow, monkeypatch)
    assert read(check_pairs(flow.device, None, device), flow) == value
