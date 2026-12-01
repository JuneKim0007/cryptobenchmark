"""The guide end to end on the fixtures: recorded results, the demo app, scripted model answers, no device."""
import shutil

import pytest
import yaml

from repair_fixture import digests

from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.paths import BENCHMARK_COVERAGE, EDITS, HARNESS, MANIFEST, PRIMITIVES_MISSING, REPLACEMENTS, GroupingTree
from cryptobench.stages.verification.scope import generate as scope_generate
from cryptobench.stages.verification.scope import harness as scope_harness
from perfrepair.ai.parse.grouping_assign import command as assign_cmd
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.engine.outbox import active_outbox
from perfrepair.ai.select.command import dry_run
from perfrepair.check.run import validate_run
from perfrepair.grouping.report.checks import report
from perfrepair.screen.catalog import screening_catalog
from testkit.capture import log_records
from testkit.fakes.transport import transport
from testkit.flows.perf_repair.guide import first_option, guide, guide_from_root, run_steps
from testkit.flows.perf_repair.model import LIBRARY
from testkit.flows.perf_repair.names import APP, RECORDED
from testkit.flows.perf_repair.recorded import with_results
from testkit.flows.perf_repair.stage import pipeline_runs

STEPS = ("prerequisites", "targets", "grouping", "interop", "app", "dossier", "upgrade", "replace", "edit", "harness")


def problems(run):
    return {k: v for k, v in validate_run(run, screening_catalog(None)).items() if v}


def dry_chain(run, g, code, ends):
    harness = yaml.safe_load(g.paths.harness.read_text())
    read = scope_harness.read(g.paths.harness)
    plan, _ = scope_generate.generate(g.paths.harness, run / "root", run / "scoped", compiler=lambda root: [])
    records = yaml.safe_load(plan.read_text())["scopes"]
    by_function = {}
    for r in records:
        by_function.setdefault(r["function"], []).append((r["status"], r.get("reason")))
    return (code, sorted({(step, outcome) for step, outcome, _ in ends}), problems(run), len(harness["scopes"]),
            [s["current"] == s["option"] for s in harness["scopes"]],
            {(s.id, s.current, s.option) for s in read.scopes} ^ {(s["id"], s["current"], s["option"]) for s in harness["scopes"]},
            sorted({r["id"] for r in records} ^ {s["id"] for s in harness["scopes"]}), [bool(r["current"]) for r in records],
            [r["inputs"] for r in records], by_function)


def device_report(run, g, code, ends):
    doc = read_json(g.paths.report)
    passed = [s for s in doc["scopes"] if s["interop"]["status"] == "passed"]
    return (code, sorted({("device", "ok", None), ("report", "ok", None)} & set(ends)), len(passed), doc["funnel"]["interopPassed"],
            [s["inputs"] for s in passed], [line for line in g.paths.report_md.read_text().splitlines() if line.startswith("- inputs:")], problems(run))


def stopped_at(run, g, code, ends):
    return code, [(step, stop) for step, outcome, stop in ends if outcome == "stop"][-1:]


def without_grouping(run, monkeypatch, tmp_path):
    shutil.rmtree(GroupingTree(run).root)


def singletons(run, monkeypatch, tmp_path):
    """A device folder grouped by the dry-run model: every group a singleton, so no options."""
    folder = tmp_path / "singletons"
    from perfrepair.data_handler.inbound.__main__ import main as inbound
    from perfrepair.grouping.build.stage import build_stage
    assert inbound(["--device-results", str(with_results(folder))]) == 0
    build_stage(RECORDED / "manifest.yaml", folder, screening_catalog(None))
    paths = GroupingTree(folder)
    decide(GroupingKind(paths), charter(LIBRARY), assign_cmd.dry_run(), paths.root, echo=lambda _: None)
    report(paths)
    return folder


def no_catalog(g, tmp_path):
    from perfrepair.config.load import load
    settings = tmp_path / "perfrepair.yaml"
    settings.write_text(f"device:\n  screening:\n    catalog: {tmp_path / 'absent.yaml'}\n")
    g.settings = load(settings, {}, {})


def mono(tmp_path):
    for name in ("a", "b"):
        shutil.copytree(APP, tmp_path / "mono" / name)
    return tmp_path / "mono"


def moved_app(tmp_path):
    shutil.copytree(APP, tmp_path / "app")
    return tmp_path / "app"


def gated(found):
    def patch(monkeypatch):
        from perfrepair.guide import app_steps
        monkeypatch.setattr(app_steps, "app_gate", lambda device, app, root: found)
    return patch


def blocking():
    from perfrepair.validation.finding import ADVISORY, BLOCKING, Violation
    return [Violation("key_contract_agrees", BLOCKING, "group g1", ("group g1",), "split it"),
            Violation("interop_not_run", ADVISORY, "group g2", ("group g2",), "run it")]


# id, the folder's change (given run, monkeypatch, tmp_path; returns another folder or None), the app (given tmp_path; None: the fixture's),
# the model (given the folder and the app), the guide's change, a patch, on a device, the fixtures it asks for, the read, its value
FLOWS = [
    ("the-dry-guide-chains-every-step-to-a-harness-cryptobenchmark-reads", None, None, lambda run, app: transport(first_option(run)), None, None,
     False, (), dry_chain,
     (0, sorted((s, "ok") for s in STEPS), {}, 1, [False], set(), [], [True], [{"inputSize": 1024, "keySize": 128, "from": "run"}],
      {"seal": [("compiled", None)]})),
    ("the-device-guide-checks-through-the-pipeline-and-reports", None, None, lambda run, app: transport(first_option(run)), None, None, True, (),
     device_report, (0, [("device", "ok", None), ("report", "ok", None)], 1, 1, [{"inputSize": 1024, "keySize": 128, "from": "run"}],
                     ["- inputs: input 1024 B, key 128 bits, from run", *["- inputs: n/a (not in harness.yaml)"] * 11], {})),
    ("a-failing-device-run-stops-with-its-code", None, None, lambda run, app: transport(first_option(run)), None,
     lambda m, fake: fake(exit=3), True, (), lambda run, g, code, ends: (*stopped_at(run, g, code, ends), g.paths.report.exists()),
     (1, [("device", "pipeline_failed")], False)),
    ("a-run-without-grouping-says-how-to-make-it", without_grouping, None, lambda run, app: dry_run(), None, None, False, (), stopped_at,
     (1, [("grouping", "missing_device_stage")])),
    ("singleton-groups-leave-no-options", singletons, None, lambda run, app: dry_run(), None, None, False, ("asked_by_model",), stopped_at,
     (1, [("dossier", "no_options")])),
    ("a-model-that-keeps-everything-stops-before-the-edit", None, None, lambda run, app: dry_run(), None, None, False, (),
     lambda run, g, code, ends: (*stopped_at(run, g, code, ends), g.paths.edits.exists()), (1, [("replace", "no_replacement")], False)),
    ("edits-that-cannot-find-their-call-stop-with-the-reasons", None, moved_app, lambda run, app: transport(first_option(run, app)), None, None,
     False, (), stopped_at, (1, [("edit", "no_edit_applied")])),
    ("a-missing-screening-catalog-stops-the-guide-before-any-step", None, None, lambda run, app: dry_run(), no_catalog, None, False, (),
     lambda run, g, code, ends: (code, ends), (1, [("prerequisites", "stop", "prerequisites_failed")])),
    ("a-folder-of-several-project-roots-is-a-coded-stop", None, mono, lambda run, app: dry_run(), None, None, False, (), stopped_at,
     (1, [("app", "several_project_roots")])),
    ("a-blocking-invariant-stops-before-the-replace-call", None, None, lambda run, app: dry_run(), None, lambda m, fake: gated(blocking())(m), False,
     (), lambda run, g, code, ends: (*stopped_at(run, g, code, ends), g.paths.replace.exists()), (1, [("replace", "invariant_failed")], False)),
    ("a-named-folder-whose-groups-json-went-missing-is-rebuilt-with-no-call", lambda run, m, t: GroupingTree(run).groups.unlink(), None,
     lambda run, app: transport(first_option(run)), None, None, False, (), lambda run, g, code, ends: (code, GroupingTree(run).groups.is_file()),
     (0, True)),
]


@pytest.mark.parametrize("change, app, model, edit, patch, device, fixtures, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_guide(request, tmp_path, monkeypatch, fake_pipeline, change, app, model, edit, patch, device, fixtures, read, value):
    for name in fixtures:
        request.getfixturevalue(name)
    run = request.getfixturevalue("run")
    run = (change(run, monkeypatch, tmp_path) if change else None) or run
    root = app(tmp_path) if app else APP
    g = guide(run, model(run, root), app=root)
    if edit:
        edit(g, tmp_path)
    if patch:
        patch(monkeypatch, fake_pipeline)
    code, ends = run_steps(g, device=device)
    assert read(run, g, code, ends) == value
    assert digests(APP) == DIGESTS


DIGESTS = digests(APP)


def damaged_yaml(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"schemaVersion": 0}))


def damaged_manifest(path):
    path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), "files": {"ghost": "no-such-file"}}))


def damaged_json(path):
    write_json(path, {**read_json(path), "app": "another"})


def damaged_decision(path):
    doc = read_json(path)
    doc["replacements"][0]["decision"] = "swap"
    write_json(path, doc)


# id, the artifact (given the guide), its damage, the words of its first problem
REPLAYED = [
    ("manifest", lambda g: MANIFEST, damaged_manifest, "does not exist"),
    ("primitives-missing", lambda g: PRIMITIVES_MISSING, damaged_yaml, "schemaVersion"),
    ("benchmark-coverage", lambda g: BENCHMARK_COVERAGE, damaged_yaml, "schemaVersion"),
    ("replacements", lambda g: f"{g.app_id}/{REPLACEMENTS}", damaged_decision, "is not one of"),
    ("edits", lambda g: f"{g.app_id}/{EDITS}", damaged_json, "another"),
    ("harness", lambda g: f"{g.app_id}/{HARNESS}", damaged_yaml, "schema"),
    ("a-malformed-repair-file", lambda g: f"{g.app_id}/{REPLACEMENTS}", lambda path: path.write_text("[1]"), "does not parse"),
]


@pytest.mark.parametrize("artifact, damage, words", [pytest.param(*row[1:], id=row[0]) for row in REPLAYED])
def test_the_replay_checks_each_artifact_and_finds_it_damaged(run, artifact, damage, words):
    g = guide(run, transport(first_option(run)))
    assert run_steps(g, device=False)[0] == 0
    name = artifact(g)
    assert validate_run(run, screening_catalog(None)).get(name, []) == []
    damage(run / name)
    found = validate_run(run, screening_catalog(None))[name]
    assert any(words in p for p in found) and words in found[0], found


@pytest.mark.usefixtures("asked_by_model")
def test_a_named_folder_with_items_undecided_asks_them(run):
    from dataclasses import replace as with_field
    shutil.rmtree(GroupingTree(run).root / "outbox")
    g = with_field(guide(run, dry_run()), grouping_args=("--agent", "dry-run"))
    _, ends = run_steps(g, device=False)
    assert ("grouping", "ok", None) in ends and len(active_outbox(GroupingTree(run).root).records()) > 0


@pytest.mark.usefixtures("asked_by_model")
def test_without_a_named_device_the_guide_makes_the_device_stage_then_reuses_it(tmp_path):
    code, first = guide_from_root(tmp_path)
    # stops.bundled_missing warn: the demo app ships a provider the fake device lacks, and the run goes on
    assert code == 1 and ("device", "bundled", "warn", "bundled_missing") in first
    assert {("device", "probe", "ran", None), ("device", "grouping", "ran", None)} <= first
    stops = {e for e in first if e[2] == "stop"}
    assert stops == {("guide", "dossier", "stop", "no_options"), ("guide", "target", "stop", "no_options")}
    device = tmp_path / "results" / "fake-api36-00000000"
    decided = sorted((device / "grouping" / "outbox").rglob("*.json"))
    assert decided
    code, again = guide_from_root(tmp_path)
    assert code == 1 and {("device", s, "reused", None) for s in ("probe", "benchmark", "inbound", "screen", "grouping")} <= again
    assert {e for e in again if e[2] == "stop"} == stops
    # device.filterByApps: a probe, then the benchmark of the used set
    assert len(pipeline_runs(tmp_path / "results")) == 2
    assert sorted((device / "grouping" / "outbox").rglob("*.json")) == decided


@pytest.mark.parametrize("chosen", [None, "stop"], ids=["warns-by-default", "stops-when-set"])
def test_an_undecided_invariant(run, tmp_path, monkeypatch, chosen):
    from perfrepair.guide import app_steps
    from perfrepair.validation.finding import UNDECIDED, Violation
    roots = []
    found = [Violation("site_line_holds_call", UNDECIDED, "scope s1", ("A.java:3", "no source"), "check it by hand")]
    monkeypatch.setattr(app_steps, "app_gate", lambda device, app, root: roots.append(root) or found)
    if chosen:
        (tmp_path / "perfrepair.yaml").write_text(f"stops: {{invariant_undecided: {chosen}}}\n")
        monkeypatch.setenv("PERFREPAIR_CONFIG", str(tmp_path / "perfrepair.yaml"))
    g = guide(run, transport(first_option(run)))
    with log_records("events") as events:
        assert run_steps(g, device=False)[0] == (1 if chosen else 0)
    [event] = [e for e in events if e.event == "finding" and e.data.get("code") == "invariant_undecided"]
    assert (event.outcome, event.detail, roots, g.paths.replace.exists()) == (chosen or "warn", "1 undecided: undecided site_line_holds_call scope s1: A.java:3; no source -> check it by hand", [APP], not chosen)
