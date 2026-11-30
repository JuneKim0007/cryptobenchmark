"""The report on a hand-built device result (one checked scope, one primitive-only, one interop failure, one kept, one rejected
edit): one table of edits -> what the report, its markdown or its validator read; the summary over two such apps; the commands."""
import json
import shutil
from pathlib import Path

import pytest
import yaml
from helpers import LATENCY_ALLOC, QUIET
from testkit.flows.perf_repair.names import LATENCY

from cryptobench.shared.paths import AppTree
from perfrepair.dto.site import (DOSSIERS_SCHEMA_VERSION, EDITS_SCHEMA_VERSION, SCOPES_SCHEMA_VERSION,
                                 SITES_SCHEMA_VERSION)
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from cryptobench.shared.document.write import write_text
from perfrepair.report.__main__ import main
from perfrepair.report.command import app_report, device_summary
from perfrepair.validation.report import validate_report
from perfrepair.validation.summary import validate_summary
from testkit.compare import Matches
from testkit.compare import Matches

F = Path(__file__).parent / "fixtures" / "report"
A, B, C, D, E = "a00000000001", "b00000000002", "c00000000003", "d00000000004", "e00000000005"
CURRENT, OPTION = "Cipher|AES/GCM/NoPadding|Slow", "Cipher|AES/GCM/NoPadding|Fast"
ESTIMATE = {"metric": "timeNs", "ratio": 0.7, "pImprove": 0.99, "n": 50, "configuration": "ENCRYPT key 128 input 1024 WARM"}


def _scope(sid, line, pattern="notFixed", reason="unknown_default"):
    return {"id": sid, "app": "shop", "file": "src/Shop.java", "line": line, "function": f"f{line}", "pattern": pattern,
            "patternReason": reason}


def make_app(run, name="shop", checked=True):
    paths = AppTree(run, name)
    paths.root.mkdir(parents=True)
    write_json(paths.facts, {"root": str((run / f"{name}-source").resolve())})
    scopes = [_scope(s, i) for i, s in enumerate((A, B, C, D, E), 1)]
    write_json(paths.sites, {"schemaVersion": SITES_SCHEMA_VERSION, "sites": [{}] * 6})
    write_json(paths.scopes, {"schemaVersion": SCOPES_SCHEMA_VERSION, "scopes": scopes})
    write_json(paths.units, {"schemaVersion": 1, "app": name, "units": [
        {"id": "u-ab", "members": [A, B], "links": [], "sharedFunction": ["u-c"]},
        {"id": "u-c", "members": [C], "links": [], "sharedFunction": ["u-ab"]},
        {"id": "u-d", "members": [D], "links": [], "sharedFunction": []},
        {"id": "u-e", "members": [E], "links": [], "sharedFunction": []}]})
    options = [{"alias": "R1", "item": OPTION, "pins": {}, "interop": "not_run", "estimates": [ESTIMATE]}]
    write_json(paths.dossiers, {"schemaVersion": DOSSIERS_SCHEMA_VERSION, "dossiers": [{"scope": {"id": s}, "current": CURRENT, "options": options}
                                             for s in (A, B, C, E)], "noOptions": [{"scope": D, "reason": "no_alternative"}]})
    replace = {"decision": "replace", "option": OPTION, "edits": [], "risks": [], "reason": "faster"}
    write_json(paths.replacements, {"replacements": [{"scope": s, **replace} for s in (A, B, C, E)] + [
        {"scope": D, "decision": "keep", "option": None, "edits": [], "risks": [], "reason": "no_alternative"}],
        "sources": {A: "llm", B: "llm", C: "llm", E: "fallback", D: "static"}})
    write_json(paths.edits, {"schemaVersion": EDITS_SCHEMA_VERSION, "edits": [{"scope": s, "status": "applied", "reason": None, "diff": "x"} for s in (A, B, C)]
                             + [{"scope": E, "status": "rejected", "reason": "call_moved", "diff": ""}]})
    write_text(paths.harness, yaml.safe_dump({"scopes": [{"id": s} for s in (A, B, C)]}))
    if checked:
        paths.scoped_plan.parent.mkdir(parents=True)
        shutil.copy(F / "scoped-plan.yaml", paths.scoped_plan)
    return paths


def rows(doc):
    return {s["scope"]: s for s in doc["scopes"]}


@pytest.fixture(autouse=True)
def app(tmp_path):
    return make_app(tmp_path)


def plan(change):
    def edit(app):
        doc = yaml.safe_load(app.scoped_plan.read_text())
        for record in doc["scopes"]:
            record.update(change.get(record["id"], {}))
        write_text(app.scoped_plan, yaml.safe_dump(doc))
    return edit


def edit_json(name, change):
    def edit(app):
        doc = read_json(getattr(app, name))
        change(doc)
        write_json(getattr(app, name), doc)
    return edit


def scope_row(sid, **fields):
    return lambda doc: next(s for s in doc["scopes"] if s["id"] == sid).update(fields)


def edit_row(sid, **fields):
    return lambda doc: next(r for r in doc["edits"] if r["scope"] == sid).update(fields)


def merged_units(doc):
    doc["units"] = [u for u in doc["units"] if u["id"] not in ("u-c", "u-d")] + [
        {"id": "u-cd", "members": [C, D], "links": [], "sharedFunction": []}]


def named_project(app):
    source = app.root.parent / "shop-source"
    source.mkdir()
    (source / "settings.gradle.kts").write_text('rootProject.name = "Shop App"\n')


def lines(*wanted):
    """The markdown's lines that start with one of wanted, in order."""
    return lambda doc, app: [line for line in app.report_md.read_text().splitlines() if line.startswith(wanted)]


def problems(change):
    def read(doc, app):
        bad = json.loads(json.dumps(doc))
        change(bad)
        return validate_report(bad, "shop")
    return read


def field(sid, *keys):
    return lambda doc, app: tuple(rows(doc)[sid][k] for k in keys) if len(keys) > 1 else rows(doc)[sid][keys[0]]


EVIDENCE = ["Primitive evidence (the benchmark's cases, measured before the recommendation):",
            "- timeNs at ENCRYPT key 128 input 1024 WARM: ratio 0.700, pImprove 0.99"]
REASON = "nondeterministic_output: two calls of before differ on one input"
UNCHECKED = plan({A: {"interop": {"check": "same_output", "result": "unchecked", "reason": REASON}},
                  B: {"status": "not_measurable", "reason": "no_operation"},
                  C: {"status": "not_comparable", "interop": {"check": "same_output", "result": "not_comparable",
                                                              "reason": "identity_only_output: X has no value equality"}}})
NO_DEVICE_RUN = {"status": "not_run", "reason": "no_device_run: checked/scoped/scoped-plan.yaml absent"}

# id, the edit to the app's files, what is read of (report, app) -> its value
ROWS = [
    ("a-replaced-scope-reports-its-decision", None, field(A, "decision"),
     {"decision": "replace", "reason": "faster", "source": "llm", "needs": []}),
    ("a-replaced-scope-reports-its-steps", None, field(A, "current", "option"), (CURRENT, OPTION)),
    ("a-checked-scope-is-applied-compiled-and-passed", None, lambda doc, app: (rows(doc)[A]["edit"]["status"], rows(doc)[A]["compile"],
                                                                               rows(doc)[A]["interop"], rows(doc)[A]["primitive"]),
     ("applied", {"status": "compiled", "reason": None}, {"status": "passed", "reason": None, "check": "same_output"}, [ESTIMATE])),
    ("a-scope-missing-an-input-is-primitive-only", None, field(B, "compile"),
     {"status": "primitive_only", "reason": "missing_input: inputSize for in"}),
    ("an-interop-failure", None, field(C, "interop"), {"status": "interop_failed", "reason": "outputs_differ", "check": "same_output"}),
    ("a-kept-scope-is-static-and-skipped", None, lambda doc, app: (rows(doc)[D]["decision"]["source"], rows(doc)[D]["edit"]["status"]),
     ("static", "skipped")),
    ("a-rejected-edit", None, field(E, "edit"), {"status": "rejected", "reason": "call_moved"}),
    ("a-row-carries-no-number", None, lambda doc, app: {"metrics", "verdict", "label", "thermal", "measuredBy"} & set(rows(doc)[A]), set()),
    ("the-funnel", None, lambda doc, app: doc["funnel"], {"sites": 6, "scopes": 5, "units": 4, "withOptions": 4, "recommend": 0,
                                                          "replace": 4, "unitsReplace": 3, "applied": 3, "compiled": 2, "interopPassed": 1}),
    ("the-built-report-validates", None, lambda doc, app: validate_report(doc, "shop"), []),
    ("the-markdown-carries-the-steps-and-the-primitive-evidence", None, lines("- compile: primitive_only", "Primitive evidence", "- timeNs"),
     [*EVIDENCE, "- compile: primitive_only: missing_input: inputSize for in", *EVIDENCE, *EVIDENCE, *EVIDENCE]),
    ("an-unchecked-or-not-comparable-interop-says-so", UNCHECKED,
     lambda doc, app: (rows(doc)[A]["interop"]["status"], rows(doc)[B]["compile"], rows(doc)[C]["interop"]["status"]),
     ("unchecked", {"status": "not_measurable", "reason": "no_operation"}, "not_comparable")),
    ("an-unchecked-interop-line", UNCHECKED, lines("- interop: unchecked"), [f"- interop: unchecked: {REASON} (check same_output)"]),
    ("without-a-device-run-nothing-is-checked", lambda app: shutil.rmtree(app.checked),
     lambda doc, app: (rows(doc)[A]["compile"], doc["funnel"]["interopPassed"]), (NO_DEVICE_RUN, 0)),
    ("the-validator-refuses-a-guessed-input", None, problems(lambda bad: rows(bad)[C].update(
        inputs={"inputSize": 1024, "keySize": None, "from": "guess"})), [f"{C}: inputs {{'inputSize': 1024, 'keySize': None, 'from': 'guess'}}"]),
    ("the-validator-refuses-a-wrong-funnel", None, problems(lambda bad: bad["funnel"].update(compiled=3)),
     [Matches(r"funnel \{.*'compiled': 3, .*\} is not the recount of the scope rows")]),
    ("rows-carry-the-pattern", edit_json("scopes", scope_row(A, pattern="fixed", patternReason="held_in_field")),
     field(A, "pattern", "patternReason"), ("fixed", "held_in_field")),
    ("the-report-names-the-project-and-source", named_project,
     lambda doc, app: (doc["project"], doc["source"], lines("Project:")(doc, app)),
     ("Shop App", "{source}", ["Project: Shop App. Source: {source}."])),
    ("rows-carry-their-unit-and-the-units-their-function-shares", None,
     lambda doc, app: (field(A, "unit", "sharedFunction")(doc, app), field(B, "unit")(doc, app), field(D, "sharedFunction")(doc, app),
                       len(doc["scopes"]), lines("- unit: u-ab")(doc, app)[0]),
     (("u-ab", ["u-c"]), "u-ab", [], 5, "- unit: u-ab; its function also holds u-c")),
    ("a-row-names-the-members-that-stayed-while-its-unit-was-replaced", edit_json("units", merged_units),
     lambda doc, app: ([rows(doc)[s]["stayed"] for s in (A, C, D, E)], validate_report(doc, "shop"), lines("- unit: u-cd")(doc, app)[0]),
     ([[], [D], [D], []], [], f"- unit: u-cd; stayed on what they use: {D}")),
    ("the-validator-refuses-a-stayed-member-of-a-unit-not-replaced", edit_json("units", merged_units),
     problems(lambda bad: rows(bad)[A].update(stayed=[D])), [f"{A}: stayed {[D]} is not its unit's static keeps beside a replace []"]),
    ("a-blocked-member-says-which-member-rejected-the-unit",
     edit_json("edits", edit_row(A, status="rejected", reason="unit_member_rejected", diff="", blockedBy=f"{B}: call_moved")),
     field(A, "edit"), {"status": "rejected", "reason": f"unit_member_rejected: {B}: call_moved"}),
]


def filled(value, source):
    if isinstance(value, str):
        return value.replace("{source}", source)
    if isinstance(value, (list, tuple)):
        return type(value)(filled(v, source) for v in value)
    return value


@pytest.mark.parametrize("edit, read, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_report(tmp_path, app, edit, read, value):
    if edit:
        edit(app)
    doc = app_report(tmp_path, "shop", LATENCY, **QUIET)
    assert read(doc, app) == filled(value, str((tmp_path / "shop-source").resolve()))


@pytest.mark.parametrize("edit, refusal", [
    pytest.param(lambda app: write_text(app.harness, yaml.safe_dump({"scopes": [{"id": A}]})),
                 f"scoped_plan_mismatch: {{app}}/checked/scoped/scoped-plan.yaml lists scopes {[A, B, C]}, harness.yaml lists {[A]}; "
                 "rerun the device step on this harness", id="a-plan-of-another-harness"),
    pytest.param(lambda app: app.units.unlink(), "missing_step: {app}/units.json absent; run `python3 -m perfrepair.app` first",
                 id="a-report-without-units-says-which-step-to-run"),
])
def test_report_refused(tmp_path, app, edit, refusal):
    edit(app)
    with pytest.raises(ValueError) as refused:
        app_report(tmp_path, "shop", LATENCY, **QUIET)
    assert str(refused.value) == refusal.format(app=app.root)


def two_apps(tmp_path):
    make_app(tmp_path, "slow")
    app_report(tmp_path, "shop", LATENCY, **QUIET)
    app_report(tmp_path, "slow", LATENCY_ALLOC, **QUIET)
    return device_summary(tmp_path, **QUIET), [read_json(AppTree(tmp_path, n).report) for n in ("shop", "slow")]


def one_app(tmp_path, before=None):
    if before:
        before(tmp_path)
    app_report(tmp_path, "shop", LATENCY, **QUIET)
    return device_summary(tmp_path, **QUIET), [read_json(AppTree(tmp_path, "shop").report)]


def fixed_a(tmp_path):
    edit_json("scopes", scope_row(A, pattern="fixed", patternReason="held_in_field"))(AppTree(tmp_path, "shop"))


# id, the run -> (summary, reports), what is read of (summary, reports, summary.md) -> its value
@pytest.mark.parametrize("run, read, value", [
    pytest.param(two_apps, lambda doc, reports, md: (doc["funnel"]["sites"], doc["funnel"]["interopPassed"]), (12, 2),
                 id="the-summary-sums-the-funnel"),
    pytest.param(two_apps, lambda doc, reports, md: doc["modes"], {"shop": "latency", "slow": "latency+memAlloc"},
                 id="the-summary-keeps-each-apps-mode"),
    pytest.param(two_apps, lambda doc, reports, md: [validate_summary(d, reports) for d in (
        doc, {**doc, "funnel": {**doc["funnel"], "sites": 1}}, {**doc, "modes": {}})],
                 [[], ["funnel is not the sum of byApp"], ["modes are not each report's own"]], id="the-summary-validator"),
    pytest.param(lambda tmp: one_app(tmp, fixed_a), lambda doc, reports, md: (doc["patterns"]["byApp"]["shop"], [
        line for line in md.splitlines() if line.startswith("| shop |")]),
                 ({"fixed": 1, "notFixed": 4, "unknownDefault": 4}, ["| shop | 6 | 5 | 4 | 4 | 0 | 4 | 3 | 3 | 2 | 1 |", "| shop | 1 | 4 | 4 |"]),
                 id="the-summary-counts-each-pattern"),
    pytest.param(lambda tmp: one_app(tmp, lambda t: named_project(AppTree(t, "shop"))), lambda doc, reports, md: doc["named"]["shop"]["project"],
                 "Shop App", id="the-summary-names-the-project"),
])
def test_summary(tmp_path, run, read, value):
    doc, reports = run(tmp_path)
    assert read(doc, reports, (tmp_path / "summary.md").read_text()) == value


@pytest.mark.parametrize("args, code, written", [
    pytest.param(["summary", "--device-results", "{tmp}/empty"], 1, None, id="the-summary-refuses-an-empty-run"),
    pytest.param(["app", "--device-results", "{tmp}", "--app", "{tmp}/shop-source", "--perf-mode", "latency,memAlloc"], 0, "latency+memAlloc",
                 id="the-app-command-writes-both-files"),
])
def test_command(tmp_path, app, args, code, written):
    assert main([a.format(tmp=tmp_path) for a in args]) == code
    assert (read_json(app.report)["mode"] if app.report_md.is_file() else None) == written
