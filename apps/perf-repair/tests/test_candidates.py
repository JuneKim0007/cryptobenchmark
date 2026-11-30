"""Family candidates into a dossier: maxChange decides what is offered; the gate, the report and the validators agree."""
import json
from dataclasses import replace

import pytest
from helpers import row, summary
from testkit.flows.perf_repair.names import TIMING

from perfrepair.ai.select.render import render
from perfrepair.catalog.types import Types
from perfrepair.data_handler.inbound.probe import Probe
from perfrepair.dto.change import PairDiff
from perfrepair.dto.dossier import Dossier, Estimate, Option
from perfrepair.dto.site import Scope, scope_id
from cryptobench.shared.catalogue.types import Properties, Strength, TypeRow
from perfrepair.dto.unit import Link, Stay, Unit, UnitDossiers, unit_id
from perfrepair.report.recommendations import recommendations, summed
from perfrepair.result import candidates
from perfrepair.result.candidates import Family
from perfrepair.result.dossier import available_providers, build_dossiers
from perfrepair.result.gain import no_gain
from perfrepair.validation.dossiers.against_run import validate_dossiers
from perfrepair.validation.dossiers.dossier import check_dossier
from perfrepair.validation.report import _recommendations
from perfrepair.ai.select.unit_candidates import unit_candidates
from perfrepair.dto.perf_mode import GENERIC_MODE

A, B, C, D = "TypeA|WEAK|P1", "TypeA|STRONG|P1", "TypeA|LATE|P1", "TypeA|GONE|P1"
PARAMS = {"mode": "x"}


@pytest.fixture(autouse=True)
def _key_types_of_the_rows(monkeypatch):
    """The fixture's names have no catalogue entry: every item's key type is its type row's, none."""
    monkeypatch.setattr(candidates, "entry_of", lambda engine_type, name: name)
    monkeypatch.setattr(candidates, "build_key_types", lambda entry, provider: frozenset({"none"}))


def type_row(name, bits, min_sdk=1, out=32) -> TypeRow:
    return TypeRow("fam", name, "digest", Properties(False, True, "none", "none", out, "none"), Strength(bits=bits), "S", min_sdk, "S")


TYPES = Types({("fam", n.upper()): type_row(n, b, s) for n, b, s in
               (("WEAK", 0, 1), ("STRONG", 128, 1), ("LATE", 256, 28), ("GONE", 128, 1))}, {}, frozenset({"digest"}))
GROUPS = {"groups": [], "interop": {"status": "checked", "pairs": []},
          "items": {str(n): {"qualified": q, "group": None, "runs": q != D} for n, q in enumerate((A, B, C, D), 1)}}
ROWS = [replace(row(f"r{n}", "P1", algorithm=name), parameters=PARAMS) for n, name in enumerate(("WEAK", "STRONG", "LATE"))]
M = {f"r{n}": {"timeNs": summary(100 - n), "allocationCount": None} for n in range(3)}


def scope(sinks=("return",)) -> Scope:
    return Scope(scope_id("app", "A.java", "f", 2, "TypeA.get"), "app", "A.java", 2, "TypeA.get", "f", 1, 3, "TypeA", "WEAK",
                 "P1", "explicit", None, None, sinks)


def family(top, min_sdk=21) -> Family:
    return Family({q: "fam" for q in (A, B, C, D)}, {A: "WEAK", B: "STRONG", C: "LATE", D: "GONE"}, TYPES, min_sdk, frozenset(), top)


def build(tmp_path, top, sinks=("return",)):
    (tmp_path / "A.java").write_text("void f() {\n  x();\n}\n")
    return build_dossiers("app", [scope(sinks)], {"bundled": []}, GROUPS, ROWS, M, tmp_path, None, TIMING, family(top))


def harness(tmp_path, top, available, measured=None):
    (tmp_path / "A.java").write_text("void f() {\n  x();\n}\n")
    f = Family({A: "fam", H: "fam"}, {A: "WEAK", H: "WEAK"}, TYPES, 21, frozenset(), top)
    return build_dossiers("app", [scope(("local",))], {"bundled": []}, GROUPED, H_ROWS, measured or H_M, tmp_path, None, TIMING, f, available)


def unfamilied(tmp_path):
    (tmp_path / "A.java").write_text("void f() {\n  x();\n}\n")
    return build_dossiers("app", [scope()], {"bundled": []}, GROUPS, ROWS, M, tmp_path, None, TIMING)


H = "TypeA|WEAK|HARNESS"
GROUPED = {"groups": [{"id": "g", "family": "fam", "members": [1, 2]}], "interop": {"status": "checked", "pairs": []},
           "items": {"1": {"qualified": A, "group": "g", "runs": True}, "2": {"qualified": H, "group": "g", "runs": True}}}
H_ROWS = [replace(row("a", "P1", algorithm="WEAK"), parameters=PARAMS), replace(row("h", "HARNESS", algorithm="WEAK"), parameters=PARAMS)]
H_M = {"a": {"timeNs": summary(100)}, "h": {"timeNs": summary(80)}}
SLOW = {"a": {"timeNs": summary(100)}, "h": {"timeNs": summary(2000)}}


def first_option(doc):
    return doc["dossiers"][0]["options"][0]


def not_offered(doc):
    return [(n["item"], n["change"], n["reasons"]) for n in doc["notOffered"]]


# id, the build (given tmp_path), the read of the dossiers document, its value, the scopes and groups validate_dossiers holds it to
BUILDS = [
    ("drop-in-offers-no-other-class-and-keeps-it-as-a-recommendation", lambda t: build(t, "drop-in"),
     lambda d: (d["dossiers"], d["noOptions"][0]["reason"], [(n["item"], n["change"]) for n in d["notOffered"] if n["change"] != "rejected"]),
     ([], "not_grouped", [(B, "local-edit")]), None),
    ("local-edit-offers-the-candidate-with-its-class-and-diff", lambda t: build(t, "local-edit"),
     lambda d: (first_option(d)["item"], first_option(d)["change"], first_option(d)["diff"]),
     (B, "local-edit", {"input": "same", "key": "same", "output": "bytes", "reach": "return", "addsDependency": False}), ([scope()], GROUPS)),
    ("each-rejected-candidate-keeps-its-reason", lambda t: build(t, "local-edit"), lambda d: {n["item"]: n["reasons"] for n in d["notOffered"]},
     {C: ["unavailable"], D: ["not_measured"]}, None),
    ("a-returned-output-that-changes-is-offered-and-lists-what-to-review", lambda t: build(t, "local-edit"),
     lambda d: (first_option(d)["change"], first_option(d)["outputChanges"], first_option(d)["reach"], first_option(d)["needsReview"],
                json.dumps(first_option(d)).count("safe")), ("local-edit", True, "return", ["reach_return_unverified"], 0), None),
    ("persisted-output-is-no-option-under-local-edit", lambda t: build(t, "local-edit", ("persist",)),
     lambda d: (d["dossiers"], {n["item"]: n["change"] for n in d["notOffered"]}[B]), ([], "migration"), None),
    ("persisted-output-is-an-option-under-migration", lambda t: build(t, "migration", ("persist",)),
     lambda d: (first_option(d)["item"], first_option(d)["change"], first_option(d)["diff"]["reach"]), (B, "migration", "persist"), None),
    ("without-a-family-nothing-is-classed", unfamilied, lambda d: (d["notOffered"], d["maxChange"]), ([], "drop-in"), None),
    ("a-harness-only-provider-the-app-does-not-ship-is-no-drop-in", lambda t: harness(t, "drop-in", {"P1"}),
     lambda d: (d["dossiers"], d["noOptions"][0]["reason"], [(n["item"], n["change"], n["diff"]["addsDependency"]) for n in d["notOffered"]]),
     ([], "none_available", [(H, "migration", True)]), None),
    ("under-migration-it-is-an-option-whose-diff-adds-a-dependency", lambda t: harness(t, "migration", {"P1"}),
     lambda d: [(o["item"], o["change"], o["diff"]["addsDependency"], o["diff"]["output"]) for o in d["dossiers"][0]["options"]],
     [(H, "migration", True, "same")], ([scope(("local",))], GROUPED)),
    ("a-provider-the-app-ships-stays-a-drop-in", lambda t: harness(t, "drop-in", {"P1", "HARNESS"}),
     lambda d: [(o["item"], "change" in o) for o in d["dossiers"][0]["options"]], [(H, False)], None),
    ("a-twenty-times-slower-candidate-is-rejected-no-gain-and-the-scope-says-so", lambda t: harness(t, "drop-in", {"P1", "HARNESS"}, SLOW),
     lambda d: (d["dossiers"], d["noOptions"], not_offered(d)), ([], [{"scope": scope().id, "reason": "no_gain"}], [(H, "rejected", ["no_gain"])]),
     ([scope(("local",))], GROUPED)),
]


@pytest.mark.parametrize("built, read, value, held", [pytest.param(*row_[1:], id=row_[0]) for row_ in BUILDS])
def test_build(tmp_path, built, read, value, held):
    doc = built(tmp_path)
    assert read(doc) == value
    if held:
        assert validate_dossiers(doc, *held, None) == []


def within_max_change(tmp_path):
    doc = build(tmp_path, "local-edit", ("persist",))
    doc["maxChange"] = "migration"
    return validate_dossiers(doc, [scope(("persist",))], GROUPS, None)


# id, the problems (given tmp_path), a substring one of them holds
REFUSED = [
    ("an-option-above-max-change", lambda t: check_dossier(build(t, "migration", ("persist",))["dossiers"][0], "app", TIMING, "local-edit")[1],
     "above maxChange local-edit"),
    ("a-recommendation-within-max-change", within_max_change, "within maxChange"),
    ("a-report-recommendation-within-max-change", lambda t: _recommendations(
        {"maxChange": "migration", "recommendations": [{"scope": "s", "item": B, "change": "migration"}], "rejected": {}}), ""),
    ("a-no-gain-option", lambda t: check_dossier(Dossier(scope(), "src", A, (Option("R1", H, {}, "pass", (_estimate(20.0, 0.0),)),)).to_json(),
                                                 "app", TIMING)[1], "no_gain"),
]


@pytest.mark.parametrize("problems, words", [pytest.param(*row_[1:], id=row_[0]) for row_ in REFUSED])
def test_refused(tmp_path, problems, words):
    found = problems(tmp_path)
    assert found and any(words in p for p in found), found


FASTER = Estimate("timeNs", 0.6, 0.99, 50, "OP key 1 input 1 p")


def one_unit(change="local-edit") -> UnitDossiers:
    d = Dossier(scope(("local",)), "src", A, (Option("R1", B, {}, "not_planned", (FASTER,), change=change, diff=PairDiff("same", "same", "bytes", "local")),))
    return UnitDossiers(Unit(unit_id("app", [d.key]), (d.key,)), (d,))


def pair():
    diff = PairDiff("same", "same", "bytes", "local")
    a = Dossier(replace(scope(("local",)), id="a"), "src", A, (Option("R1", B, {}, "not_planned", (FASTER,), change="local-edit", diff=diff),))
    b = Dossier(replace(scope(("local",)), id="b"), "src", A, (Option("R1", B, {}, "not_planned", (FASTER,), change="local-edit", diff=diff),))
    return UnitDossiers(Unit("u", ("a", "b"), (Link("inverse", "a", "b", (1,), (2,), "key"),)), (a, b))


PAIR = pair()

# id, the unit, maxChange, its candidates (item, decision)
UNIT_CANDIDATES = [
    ("a-pick-within-max-change-is-a-candidate", one_unit(), "local-edit", [(B, "replace")]),
    ("a-local-edit-above-drop-in-is-no-candidate", one_unit("local-edit"), "drop-in", []),
    ("a-migration-above-local-edit-is-no-candidate", one_unit("migration"), "local-edit", []),
    ("inverse-sides-above-drop-in-end-on-one-item", PAIR, "local-edit", [(B, "replace")]),
    ("an-inverse-side-alone-above-drop-in-is-none", UnitDossiers(replace(PAIR.unit), (PAIR.dossiers[0],), (Stay("b", A, "no_alternative"),)),
     "local-edit", []),
]


@pytest.mark.parametrize("unit, top, found", [pytest.param(*row_[1:], id=row_[0]) for row_ in UNIT_CANDIDATES])
def test_unit_candidates(unit, top, found):
    assert [(c.item, c.decision) for c in unit_candidates(unit, GENERIC_MODE, top)] == found


PLAIN = Dossier(scope(), "src", A, (Option("R1", B, {}, "pass"),))

# id, the unit (given tmp_path), the line, whether the message holds it
RENDERED = [
    ("the-class-and-diff-of-an-option-above-drop-in", lambda t: one_unit(), "change: local-edit | input same | key same | output bytes | reach local", True),
    ("no-class-on-a-drop-in", lambda t: UnitDossiers(Unit(unit_id("app", [PLAIN.key]), (PLAIN.key,)), (PLAIN,)), "change:", False),
    ("a-migration-that-adds-a-dependency", lambda t: UnitDossiers(Unit("u", (scope().id,)), (Dossier.from_json(
        harness(t, "migration", {"P1"})["dossiers"][0]),)), "adds a dependency", True),
]


@pytest.mark.parametrize("unit, line, held", [pytest.param(*row_[1:], id=row_[0]) for row_ in RENDERED])
def test_rendered(tmp_path, unit, line, held):
    assert (line in render(unit(tmp_path))) is held


def test_a_drop_in_option_writes_no_change_and_its_output_stays():
    written = Option("R1", B, {}, "pass").to_json()
    assert set(written) == {"alias", "item", "pins", "interop", "screen", "estimates", "track", "outputChanges", "reach", "needsReview"}
    assert (written["outputChanges"], written["needsReview"]) == (False, [])


def test_the_report_recommends_above_max_change_and_counts_rejects(tmp_path):
    report = recommendations(build(tmp_path, "local-edit", ("persist",)))
    assert (report["maxChange"], [(n["item"], n["change"]) for n in report["recommendations"]], report["rejected"], _recommendations(report)) == (
        "local-edit", [(B, "migration")], {"not_measured": 1, "unavailable": 1}, [])
    assert summed([report, report]) == {"recommendations": {"migration": 2}, "rejected": {"not_measured": 2, "unavailable": 2}}


def test_a_candidate_of_the_same_name_is_left_to_grouping():
    f = Family({A: "fam", "TypeA|weak|P2": "fam"}, {A: "WEAK", "TypeA|weak|P2": "weak"}, TYPES, 21)
    assert f.items(A, set()) == []


@pytest.mark.parametrize("app, available", [
    ({"bundled": [{"artifact": "org.example:lib", "providerName": "Lib"}, {"artifact": "org.example:none", "providerName": None}]}, {"P1", "Lib", "Ours"}),
    ({}, {"P1"})], ids=["the-platform-and-what-the-app-ships-also-under-the-harness-name", "the-platform-alone"])
def test_available_providers(app, available):
    assert available_providers(frozenset({"P1"}), {"Ours": "org.example:lib", "Other": "org.example:other"}, app) == available


def test_the_probe_names_a_harness_providers_artifact_without_its_version():
    probe = Probe({"providers": [{"name": "P1", "origin": "platform"}, {"name": "Ours", "origin": "bundled", "artifact": "org.example:lib:1.2"}]})
    assert probe.harness_artifacts() == {"Ours": "org.example:lib"}


def _estimate(ratio, p, metric="timeNs", n=9):
    return Estimate(metric, ratio, p, n, "OP key 1 input 1 p")


# id, the estimates, whether they are no gain: one metric proven worse and none better
NO_GAIN = [
    ("proven-slower", (_estimate(20.0, 0.0),), True),
    ("proven-slower-and-more-allocation", (_estimate(20.0, 0.0), _estimate(1.5, 0.01, "allocationCount")), True),
    ("proven-slower-but-less-allocation", (_estimate(20.0, 0.0), _estimate(0.9, 0.99, "allocationCount")), False),
    ("within-noise", (_estimate(1.01, 0.0),), False),
    ("not-proven", (_estimate(20.0, 0.4),), False),
    ("one-window-reading", (_estimate(20.0, None, n=1),), False),
    ("no-estimate", (), False),
    ("a-single-window-reading-does-not-save-a-proven-slower-option", (_estimate(1.5, 0.0), _estimate(1.56, None, n=1)), True),
    ("a-single-window-reading-that-improves-keeps-the-trade-off", (_estimate(1.5, 0.0), _estimate(0.8, None, n=1)), False),
    ("an-unchanged-metric-does-not-save-a-proven-slower-option", (_estimate(1.5, 0.0), _estimate(1.0, 0.5)), True),
]


@pytest.mark.parametrize("estimates, want", [pytest.param(*row_[1:], id=row_[0]) for row_ in NO_GAIN])
def test_no_gain(estimates, want):
    assert no_gain(estimates) is want
