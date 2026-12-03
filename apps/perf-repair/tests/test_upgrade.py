"""A broken use: never a broken option, the list or the model's secure choice, an edit or a person's, one report line."""
import json
from dataclasses import replace

import pytest
from helpers import QUIET, row, summary
from testkit.flows.perf_repair.model import LIBRARY, logged

from cryptobench.shared.paths import AppTree
from perfrepair.ai.select.command import select_upgrades
from perfrepair.ai.select.upgrade_render import render
from testkit.fakes.transport import transport
from perfrepair.catalog.types import types
from perfrepair.catalog.upgrades import Upgrades, UpgradesError, upgrades
from perfrepair.dto.perf_mode import PerfMode
from perfrepair.dto.screen import Verdict, refused_target
from perfrepair.dto.site import REPLACEMENTS_SCHEMA_VERSION, SCOPES_SCHEMA_VERSION, Scope, scope_id
from perfrepair.dto.unit import Unit, unit_id
from perfrepair.dto.upgrade import Upgrade, UpgradeItem
from perfrepair.repair.__main__ import _load
from perfrepair.report.markdown import _broken_uses
from perfrepair.result.candidates import Family
from perfrepair.result.dossier import build_dossiers
from perfrepair.result.unit_dossiers import by_unit
from perfrepair.result.upgrades import needs_person
from perfrepair.validation.dossiers.against_run import validate_dossiers

LATENCY = PerfMode(("latency",))
APP = "app"
MD5, MD5_OTHER = "MessageDigest|MD5|P1", "MessageDigest|MD5|P2"
SHA1 = "MessageDigest|SHA-1|P1"
SHA256, SHA512, SHA224 = "MessageDigest|SHA-256|P1", "MessageDigest|SHA-512|P1", "MessageDigest|SHA-224|P1"
ITEMS = (MD5, MD5_OTHER, SHA1, SHA256, SHA512, SHA224)
NAME = {q: q.split("|")[1] for q in ITEMS}
STATUS = {MD5: "broken", MD5_OTHER: "broken", SHA1: "broken", SHA256: "accepted", SHA512: "accepted", SHA224: "accepted"}
GROUPS = {"groups": [{"id": "g", "members": [1, 2]}],
          "items": {str(n): {"qualified": q, "group": "g" if n < 3 else None, "runs": True} for n, q in enumerate(ITEMS, 1)},
          "interop": {"status": "not_run", "pairs": []}}
VERDICTS = {q: Verdict(STATUS[q], "r", "S", NAME[q]) for q in ITEMS}
# the slowest current, and SHA-512 proven slower than the broken one: no_gain would remove it
MEDIANS = {MD5: 100, MD5_OTHER: 90, SHA1: 80, SHA256: 300, SHA512: 200, SHA224: 50}


def _rows(names=ITEMS):
    rows = [replace(row(q, q.split("|")[2], algorithm=NAME[q], type_="MessageDigest", key_size=None, key_kind="none"),
                    parameters={}) for q in names]
    return rows, {r.rowId: {"timeNs": summary(MEDIANS[r.rowId])} for r in rows}


def _scope(algorithm="MD5", sinks=("return",)):
    return replace(Scope(scope_id(APP, "A.java", "f", 2, "MessageDigest.getInstance"), APP, "A.java", 2, "MessageDigest.getInstance",
                         "f", 1, 3, "MessageDigest", algorithm, "P1", "explicit", None, 64), sinks=sinks)


def _family(max_change="drop-in", listed=None):
    return Family({q: "digest.none" for q in ITEMS}, NAME, types(), 30, frozenset(), max_change,
                  upgrades() if listed is None else listed)


def _doc(tmp_path, s=None, names=ITEMS, family=None, verdicts=VERDICTS, units=None):
    s = s or _scope()
    (tmp_path / "A.java").write_text("void f() {\n  MessageDigest.getInstance(\"MD5\", \"P1\");\n}\n")
    rows, measurements = _rows(names)
    doc = build_dossiers(APP, [s], {"bundled": []}, GROUPS, rows, measurements, tmp_path, verdicts, LATENCY,
                         family or _family(), {"P1", "P2"})
    return by_unit(doc, units or [Unit(unit_id(APP, [s.id]), (s.id,), (), ())], [s], GROUPS)


def _write(tmp_path, doc):
    paths = AppTree(tmp_path, APP)
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.dossiers.write_text(json.dumps(doc))
    return paths


def _never_asked(*_):
    raise AssertionError("no model call")


def _state(tmp_path, doc, conversations=None):
    _write(tmp_path, doc)
    return select_upgrades(tmp_path, APP, conversations or transport(_never_asked), LIBRARY, **QUIET)


@pytest.mark.parametrize("current, target, refused", [
    (VERDICTS[MD5], VERDICTS[SHA1], True), (VERDICTS[MD5], VERDICTS[MD5_OTHER], True), (VERDICTS[MD5], VERDICTS[SHA256], False)])
def test_a_broken_target_is_refused_always_even_the_same_algorithm_from_another_provider(current, target, refused):
    assert refused_target(current, target) is refused


def _scoped(tmp_path, source, line):
    """The scope code reads from the source itself: its sinks and its lifecycle's facts, never written by hand."""
    pytest.importorskip("tree_sitter")
    from perfrepair.scope.build import build_scopes
    (tmp_path / "A.java").write_text(source)
    site = {"file": "A.java", "line": line, "call": 'MessageDigest.getInstance("MD5", "P1")', "engineType": "MessageDigest",
            "resolvedAlgorithm": "MD5", "resolvedProvider": "P1", "resolution": "explicit"}
    return build_scopes(APP, tmp_path, [site]).scopes[0]


# threema MasterKey.calcVerification: the digest is returned, stored by one caller and compared by others
CALC_VERIFICATION = """class A {
  private static byte[] calcVerification(byte[] key) {
    MessageDigest md = MessageDigest.getInstance("MD5", "P1");
    md.update(key);
    byte[] digest = md.digest();
    byte[] verification = new byte[4];
    System.arraycopy(digest, 0, verification, 0, 4);
    return verification;
  }
}
"""
COMPARED_HERE = """class A {
  static boolean same(byte[] a, byte[] b) {
    MessageDigest md = MessageDigest.getInstance("MD5", "P1");
    byte[] x = md.digest(a);
    byte[] y = md.digest(b);
    return Arrays.equals(x, y);
  }
}
"""
AGAINST_A_STORED_ONE = """class A {
  boolean check(byte[] key) {
    MessageDigest md = MessageDigest.getInstance("MD5", "P1");
    byte[] mine = md.digest(key);
    return Arrays.equals(mine, verification);
  }
}
"""


def classed_as(reason, keep=False):
    """candidates.classify refusing every member with reason."""
    def patch(monkeypatch):
        import perfrepair.result.candidates as candidates
        real = candidates.classify
        monkeypatch.setattr(candidates, "classify", lambda *a: replace(real(*a), change="rejected", reasons=(reason,)))
    return patch


def options_of(doc):
    return [o["item"] for r in doc["upgrades"] for o in r["options"]]


UNLISTED = dict(family=lambda t: _family(listed=Upgrades({})))

# id, the build's knobs (s, names, family, units; a callable is called with tmp_path), the classify patch, the read of the dossiers
# document, its value, validate_dossiers holds none
BUILDS = [
    ("neither-broken-nor-another-provider-of-it-is-offered", {}, None,
     lambda d: (d["dossiers"], [n["reason"] for n in d["noOptions"]], sorted(set(options_of(d)) & {MD5, MD5_OTHER, SHA1})), ([], ["broken_use"], []), True),
    ("a-listed-upgrade-is-the-lists-targets-best-first-whatever-no-gain-says", {"s": lambda t: _scope(sinks=("local",))}, None,
     lambda d: (options_of(d), d["upgrades"][0]["identified"], [n["reasons"][0] for n in d["notOffered"] if n["item"] == SHA224]),
     ([SHA512, SHA256], True, ["not_listed"]), False),
    ("an-unlisted-broken-use-offers-the-accepted-measured", UNLISTED, None, lambda d: (d["upgrades"][0]["identified"], options_of(d)),
     (False, [SHA224, SHA512, SHA256]), False),
    ("a-list-with-no-measured-target-falls-to-the-model-among-what-is-measured", {"names": (MD5, MD5_OTHER, SHA1, SHA224)}, None,
     lambda d: (d["upgrades"][0]["identified"], options_of(d)), (False, [SHA224]), False),
    ("no-accepted-option-is-a-report-line", {"names": (MD5, MD5_OTHER, SHA1)}, None, lambda d: (d["upgrades"], [n["reason"] for n in d["noOptions"]]),
     ([], ["no_secure_option"]), True),
    ("a-linked-member-is-listed", {"units": lambda t: [Unit(unit_id(APP, [_scope().id, "other"]), (_scope().id, "other"), (), ())]}, None,
     lambda d: d["upgrades"][0]["linked"], ["other"], False),
    *((f"a-refused-accepted-measured-member-is-a-persons-{reason}", {}, classed_as(reason), lambda d: (d["upgrades"], d["noOptions"]),
       ([], [{"scope": _scope().id, "reason": f"person_judges: {reason}"}]), True) for reason in ("deterministic_lost", "strength_unknown")),
    ("no-secure-option-only-when-the-family-has-no-accepted-measured-member", {"names": (MD5, MD5_OTHER, SHA1)}, classed_as("deterministic_lost"),
     lambda d: [n["reason"] for n in d["noOptions"]], ["no_secure_option"], False),
]


def doc_of(tmp_path, knobs):
    return _doc(tmp_path, **{k: v(tmp_path) if callable(v) else v for k, v in knobs.items()})


@pytest.mark.parametrize("knobs, patch, read, value, valid", [pytest.param(*row_[1:], id=row_[0]) for row_ in BUILDS])
def test_build(tmp_path, monkeypatch, knobs, patch, read, value, valid):
    if patch:
        patch(monkeypatch)
    doc = doc_of(tmp_path, knobs)
    assert read(doc) == value
    if valid:
        assert validate_dossiers(doc, [_scope()], GROUPS, VERDICTS) == []


def test_the_validator_refuses_a_broken_option_in_an_upgrades_row(tmp_path):
    doc = _doc(tmp_path)
    doc["upgrades"][0]["options"][0] |= {"item": SHA1, "screen": "broken"}
    assert any("is not accepted" in p for p in validate_dossiers(doc, [_scope()], GROUPS, VERDICTS))


def submit(option, reason="fits"):
    return {"tool": "submit", "args": {"option": option, "reason": reason}}


def picked(u):
    return {"status": u.status, "option": u.option, "source": u.source, "needs": u.needs, "edits": [e.kind for e in u.edits],
            "algorithm": [e.algorithm for e in u.edits], "review": list(u.review)}


# id, the build's knobs (as BUILDS), the classify patch, the model's answers (None: never asked), review, the row's fields
ROWS = [
    ("a-listed-upgrade-asks-no-model", {"s": lambda t: _scope(sinks=("local",))}, None, None, False,
     {"status": "upgraded", "option": SHA512, "source": "list", "edits": ["set_algorithm"], "algorithm": ["SHA-512"]}),
    ("an-unlisted-broken-use-is-asked-once-and-chooses-among-the-accepted-measured", UNLISTED, None,
     lambda *_: submit("R2"), False, {"option": SHA512, "source": "llm", "asked": 1}),
    *((f"stored-or-sent-output-is-a-persons-{sinks[0]}", {"s": lambda t, sinks=sinks: _scope(sinks=sinks)}, None, None, False,
       {"status": "needs_migration", "edits": [], "option": SHA512, "needs": needs})
      for sinks, needs in ((("persist",), ("persisted_data", "reach_persist")), (("network",), ("wire_format", "reach_persist")),
                           (("unknown",), ("unknown_sink", "reach_unknown")))),
    ("local-output-goes-through-the-edit-step", {"s": lambda t: _scope(sinks=("local",))}, None, None, False, {"status": "upgraded"}),
    ("a-linked-member-is-a-persons", BUILDS[5][1], None, None, False, {"status": "needs_migration", "needs": ("linked_members", "reach_return_unverified")}),
    ("no-accepted-option-and-the-run-goes-on", {"names": (MD5, MD5_OTHER, SHA1)}, None, None, False,
     {"status": "no_secure_option", "option": None, "source": "static"}),
    ("a-dropped-answer-is-a-persons-not-an-edit", UNLISTED, None, lambda *_: submit("R9", "x"), False,
     {"status": "needs_migration", "source": "fallback", "needs": ("model_dropped",)}),
    ("none-is-no-answer-for-a-broken-use", UNLISTED, None, [submit("none", "keep it"), submit("R1", "fastest")], False,
     {"option": SHA224, "source": "llm"}),
    ("review-reads-a-broken-use-pick-that-edits-code", {"s": lambda t: _scope(sinks=("local",)), **UNLISTED}, None,
     lambda task, *_: {"tool": "verdict", "args": {"verdict": "accept", "reason": "ok"}} if task.name == "review" else submit("R2"), True,
     {"edits": ["set_algorithm"]}),
    ("review-never-reads-a-person-s-row", {"s": lambda t: _scope(sinks=("persist",)), **UNLISTED}, None,
     lambda task, *_: {"tool": "verdict", "args": {"verdict": "accept", "reason": "ok"}} if task.name == "review" else submit("R2"), True,
     {"edits": []}),
    *((f"a-refused-accepted-measured-member-is-a-persons-{reason}", {}, classed_as(reason), None, False,
       {"status": "needs_migration", "needs": (reason,), "option": None, "source": "static"}) for reason in ("deterministic_lost", "strength_unknown")),
    ("a-returned-output-on-the-calc-verification-shape-is-a-persons", {"s": lambda t: _scoped(t, CALC_VERIFICATION, 3)}, None, None, False,
     {"status": "needs_migration", "edits": [], "option": SHA512, "needs": ("reach_return_unverified",)}),
    ("a-comparison-with-a-reference-from-elsewhere-is-a-persons", {"s": lambda t: _scoped(t, AGAINST_A_STORED_ONE, 3)}, None, None, False,
     {"status": "needs_migration", "needs": ("reach_return_unverified",)}),
    ("an-output-compared-and-discarded-in-its-function-is-an-edit", {"s": lambda t: _scoped(t, COMPARED_HERE, 3)}, None, None, False,
     {"status": "upgraded", "needs": (), "review": ["reach_return_unverified", "output_length_changes"]}),
]


@pytest.mark.parametrize("knobs, patch, answers, review, want", [pytest.param(*row_[1:], id=row_[0]) for row_ in ROWS])
def test_row(tmp_path, monkeypatch, knobs, patch, answers, review, want):
    if patch:
        patch(monkeypatch)
    doc = doc_of(tmp_path, knobs)
    _write(tmp_path, doc)
    agent = transport(answers if answers is not None else _never_asked)
    [u] = select_upgrades(tmp_path, APP, agent, LIBRARY, review=review, **QUIET).rows.values()
    asked = len(agent.turns)
    assert {k: {**picked(u), "asked": asked}[k] for k in want} == want
    if review:
        assert len(logged(tmp_path, "review")) == int(bool(u.edits))
    # a rerun on the stored answers asks nothing
    select_upgrades(tmp_path, APP, agent, LIBRARY, **QUIET)
    assert len(agent.turns) == asked
    if want.get("status") == "upgraded":
        assert u.replacement().decision == "replace" and u.replacement().edits == u.edits


def test_a_reviewer_s_unidentified_leaves_a_broken_use_to_a_person(tmp_path):
    _write(tmp_path, doc_of(tmp_path, {"s": lambda t: _scope(sinks=("local",)), **UNLISTED}))
    agent = transport(lambda task, *_: {"tool": "verdict", "args": {"verdict": "unidentified", "reason": "not visible"}} if task.name == "review"
                      else submit("R2"))
    [u] = select_upgrades(tmp_path, APP, agent, LIBRARY, review=True, **QUIET).rows.values()
    assert (u.status, u.source, u.reason, u.needs) == ("needs_migration", "fallback", "review: not visible", ("review_unidentified",))


def test_the_scope_reads_the_sinks_and_the_comparison_from_the_source(tmp_path):
    for n in "abc":
        (tmp_path / n).mkdir()
    assert [(s.sinks, s.lifecycle.outputCompared) for s in (_scoped(tmp_path / n, src, 3) for n, src in
            (("a", CALC_VERIFICATION), ("b", AGAINST_A_STORED_ONE), ("c", COMPARED_HERE)))] == [
        (("return",), False), (("return",), False), (("return",), True)]


def test_the_slice_shows_the_site_sinks_reach_and_candidates_only(tmp_path):
    item = UpgradeItem.from_json(_doc(tmp_path, family=_family(listed=Upgrades({})))["upgrades"][0])
    text = render(item)
    assert "sinks: return" in text and "reach: return" in text and f"R1 = {SHA224}" in text and "timeNs 50" in text
    assert "FUNCTION SOURCE" not in text and "EDIT KINDS" not in text


def test_an_upgraded_row_reaches_the_edit_step_over_replace_s_static_keep(tmp_path):
    paths = _write(tmp_path, {})
    keep = {"scope": "s", "decision": "keep", "option": None, "edits": [], "risks": [], "reason": "broken_use"}
    paths.replacements.write_text(json.dumps({"schemaVersion": REPLACEMENTS_SCHEMA_VERSION, "replacements": [keep]}))
    paths.scopes.write_text(json.dumps({"schemaVersion": SCOPES_SCHEMA_VERSION, "scopes": []}))
    row_ = Upgrade("s", MD5, "upgraded", SHA512, "list", "r").to_json()
    paths.upgrades.write_text(json.dumps({"schemaVersion": 1, "app": APP, "upgrades": [row_]}))
    _, replacements = _load(paths)
    assert replacements["s"].decision == "replace" and replacements["s"].option == SHA512


def test_the_report_section_says_what_each_became():
    uses = {"counts": {"upgraded": 1, "needs_migration": 1}, "rows": [
        {"file": "A.java", "line": 2, "function": "f", "current": MD5, "status": "upgraded", "option": SHA512, "source": "list",
         "needs": [], "reason": "r", "review": ["reach_return_unverified"]},
        {"file": "B.java", "line": 4, "function": "g", "current": SHA1, "status": "needs_migration", "option": SHA256, "source": "list",
         "needs": ["persisted_data"], "reason": "r", "review": []}]}
    lines = _broken_uses({"brokenUses": uses})
    assert "## Broken uses" in lines and "upgraded 1, needs_migration 1." in lines
    assert any("persisted_data" in line and "B.java:4" in line for line in lines)
    assert _broken_uses({"brokenUses": {"counts": {}, "rows": []}}) == []


def test_the_list_refuses_a_target_that_is_not_accepted_or_a_name_that_is_not_broken(tmp_path):
    bad = tmp_path / "u.yaml"
    bad.write_text("schemaVersion: 1\nfamilies:\n  digest.none:\n    SHA-256:\n      - {name: MD5, source: R2}\n      - {name: SHA-512, source: NOPE}\n")
    with pytest.raises(UpgradesError) as e:
        Upgrades.load(bad)
    assert "upgrades_not_broken" in str(e.value) and "upgrades_target" in str(e.value) and "upgrades_source" in str(e.value)


def test_every_listed_row_has_a_source_and_targets():
    assert upgrades().rows and all(targets and all(t.source for t in targets) for targets in upgrades().rows.values())
    assert upgrades().targets("digest.none", "md5") == upgrades().targets("digest.none", "MD5")


def test_a_returned_output_is_a_persons_even_when_the_option_lists_no_review(tmp_path):
    item = UpgradeItem.from_json(_doc(tmp_path)["upgrades"][0])
    assert needs_person(item, replace(item.dossier.options[0], needsReview=())) == ("reach_return_unverified",)
