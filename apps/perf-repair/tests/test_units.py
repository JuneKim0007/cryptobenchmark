import re
import shutil
from pathlib import Path

import pytest

from perfrepair.dto.lifecycle import Lifecycle, Requirement, Step
from perfrepair.dto.site import Scope, scope_id
from perfrepair.dto.unit import Link, Unit, read_units, unit_id
from perfrepair.scope.build import build_scopes
from perfrepair.scope.units.build import build_units, unit_counts, units_document
from perfrepair.scope.units.relations import read_relations
from perfrepair.validation.units import validate_units

F = Path(__file__).parent / "fixtures" / "units"
CALL = re.compile(r"(\w+)\.getInstance\(\"([^\"]*)\"\)")


def sites(file: str) -> dict[str, dict]:
    out = {}
    for n, text in enumerate((F / file).read_text().splitlines(), 1):
        marker = re.search(r"// site: (\w+)", text)
        if marker:
            m = CALL.search(text)
            out[marker.group(1)] = {"file": file, "line": n, "call": m.group(0), "engineType": m.group(1),
                                    "resolvedAlgorithm": m.group(2), "resolvedProvider": "P1", "resolution": "explicit"}
    return out


@pytest.fixture
def java(tmp_path):
    pytest.importorskip("tree_sitter_java")
    return read_file(tmp_path, "Sealer.java")


@pytest.fixture
def kotlin(tmp_path):
    pytest.importorskip("tree_sitter_kotlin")
    return read_file(tmp_path, "Held.kt")


def read_file(tmp_path, file):
    shutil.copy(F / file, tmp_path / file)
    found = sites(file)
    scopes = build_scopes("demo", tmp_path, list(found.values())).scopes
    by_marker = {m: next(s for s in scopes if s.line == site["line"]) for m, site in found.items()}
    return by_marker, build_units("demo", scopes, tmp_path), scopes


def unit_of(units, scope):
    return next(u for u in units if scope.id in u.members)


def kinds(unit):
    return sorted((k.kind, k.via) for k in unit.links)


def unit_view(by_marker, units, marker):
    """The unit holding marker's scope: its members, its links (kind, via) and the units it shares a function with, by marker."""
    name = {s.id: k for k, s in by_marker.items()}
    first = {}
    for k, s in by_marker.items():
        first.setdefault(unit_of(units, s).id, k)
    u = unit_of(units, by_marker[marker])
    return sorted(name[x] for x in u.members), kinds(u), [first[x] for x in u.sharedFunction]


SEALED = (["factory", "open", "seal"], [("inverse", "key"), ("producer_consumer", "line"), ("producer_consumer", "line"),
                                        ("shared_key", "derived")], [])
HELD = (["kt_field_generator", "kt_held", "kt_wrap"], [("producer_consumer", "field"), ("producer_consumer", "field"),
                                                       ("shared_key", "field")], [])


# id, a source and a marked site -> its unit (members, links, shared-function units)
@pytest.mark.parametrize("file, marker, unit", [
    pytest.param("Sealer.java", "seal", SEALED, id="a-key-made-once-ties-the-two-held-objects-and-their-producer"),
    pytest.param("Sealer.java", "fed_enc", (["fed_dec", "fed_enc", "generator"], [("inverse", "producer"),
                 ("producer_consumer", "parameter"), ("producer_consumer", "parameter")], []),
                 id="a-generator-returning-the-type-a-parameter-takes-feeds-the-inverse-pair"),
    pytest.param("Sealer.java", "raw_enc", (["raw_dec", "raw_enc"], [("inverse", "parameter")], []),
                 id="an-inverse-pair-taking-keys-from-callers-links-without-a-producer"),
    pytest.param("Sealer.java", "mac_first", (["mac_first"], [], ["mac_second"]), id="independent-objects-in-one-function-first"),
    pytest.param("Sealer.java", "mac_second", (["mac_second"], [], ["mac_first"]), id="independent-objects-in-one-function-second"),
    pytest.param("Sealer.java", "signer", (["signer"], [], []), id="a-parameter-the-step-does-not-name-is-not-the-key"),
    pytest.param("Sealer.java", "pair", (["pair"], [], []), id="a-pair-parameter-the-step-does-not-name"),
    pytest.param("Sealer.java", "left", (["left"], [], ["right"]), id="two-parameters-on-one-line-are-two-keys"),
    pytest.param("Sealer.java", "never", (["never"], [], []), id="an-object-never-used-links-to-nothing"),
    pytest.param("Held.kt", "kt_helper", (["kt_generator", "kt_helper"], [("producer_consumer", "call")], []), id="kotlin-helper-call"),
    pytest.param("Held.kt", "kt_held", HELD, id="kotlin-field-write-and-wrap"),
])
def test_unit(tmp_path, file, marker, unit):
    pytest.importorskip("tree_sitter_java" if file.endswith(".java") else "tree_sitter_kotlin")
    by_marker, units, _ = read_file(tmp_path, file)
    assert unit_view(by_marker, units, marker) == unit


def test_the_inverse_link_cites_the_key_line_and_each_side_s_use(java):
    m, units, _ = java
    inverse = next(k for k in unit_of(units, m["seal"]).links if k.kind == "inverse")
    made = m["factory"].line + 1
    assert (inverse.a, inverse.b, inverse.aLines, inverse.bLines) == (m["seal"].id, m["open"].id, (made, m["seal"].line + 1),
                                                                      (made, m["open"].line + 1))


def test_a_never_used_object_and_a_wrap(java, kotlin):
    assert java[0]["never"].lifecycle.status == "no_real_use"
    assert read_relations().operations(kotlin[0]["kt_wrap"]) >= {"WRAP"}


def test_units_cover_every_scope_validate_and_round_trip(java):
    _, units, scopes = java
    doc = units_document("demo", units)
    assert validate_units(doc, [s.to_json() for s in scopes]) == []
    assert read_units(doc) == units
    counts = unit_counts(units)
    assert counts["units"] == len(units) and counts["largest"] == 3 and counts["links"]["inverse"] == 3


def test_units_are_stable_across_runs(java, tmp_path):
    _, units, scopes = java
    assert build_units("demo", list(reversed(scopes)), tmp_path) == units


def scope(line, *requirements, steps=(), status="bounded"):
    sid = scope_id("demo", "A.java", "f", line, "E.getInstance")
    return Scope(sid, "demo", "A.java", line, "E.getInstance", "f", 1, 90, "Cipher", "X", "P", "explicit",
                 lifecycle=Lifecycle(status, ("field",) if status == "partially_bounded" else (), "local", tuple(steps), tuple(requirements)))


def doc_of(*units):
    return {"schemaVersion": 1, "app": "demo", "units": [u.to_json() for u in units]}


A = scope(10, Requirement("key", "field", 3, 11), steps=[Step("use", "doFinal", 12, "same")])
B = scope(20, Requirement("key", "field", 3, 21), steps=[Step("use", "doFinal", 22, "same")])
SCOPES = [A.to_json(), B.to_json()]
GOOD = Link("shared_key", A.id, B.id, (3, 11), (3, 21), "field")


def pair(*links, members=(A.id, B.id)):
    return Unit(unit_id("demo", list(members)), tuple(members), tuple(links))


def shared_function_of_no_unit():
    u = pair(GOOD)
    return doc_of(Unit(u.id, u.members, u.links, ("gone",)))


AB = unit_id("demo", [A.id, B.id])
VIAS = "{'shared_key': ('field', 'parameter', 'same_class_call', 'other_call', 'generated', 'derived', 'keystore', 'decoded', 'storage'), 'inverse': ('key', 'input', 'producer', 'parameter'), 'producer_consumer': ('line', 'call', 'field', 'parameter')}"

# id, units.json -> the validator's problems
@pytest.mark.parametrize("doc, problems", [
    pytest.param(doc_of(pair(GOOD)), [], id="a-connected-unit"),
    pytest.param(doc_of(pair()), [f"unit {AB}: its members are not connected by its links"], id="not-connected"),
    pytest.param(doc_of(pair(Link("shared_key", A.id, B.id, (99,), (3,), "field"))), [f"unit {AB}: line 99 is not in the lifecycle of {A.id}"], id="a-line-outside-the-lifecycle"),
    pytest.param(doc_of(pair(Link("shared_key", A.id, B.id, (), (3,), "field"))), [f"unit {AB}: link side {A.id} cites no line"], id="a-link-citing-no-line"),
    pytest.param(doc_of(pair(Link("other", A.id, B.id, (3,), (3,), "field"))), [f"unit {AB}: kind 'other' via 'field' is not in {VIAS}"], id="an-unknown-kind"),
    pytest.param(doc_of(pair(Link("inverse", A.id, B.id, (3,), (3,), "field"))), [f"unit {AB}: kind 'inverse' via 'field' is not in {VIAS}"], id="a-via-the-kind-does-not-take"),
    pytest.param(doc_of(pair(Link("shared_key", A.id, A.id, (3,), (3,), "field"))), [f"unit {AB}: a link of {A.id} to itself"], id="a-link-to-itself"),
    pytest.param(doc_of(Unit("0" * 12, (A.id, B.id), (GOOD,))), ["unit 000000000000: id is not unit_id of its members"], id="an-id-that-is-not-unit-id"),
    pytest.param(doc_of(pair(GOOD, members=(A.id, B.id, "nope"))), [f"unit {unit_id('demo', [A.id, B.id, 'nope'])}: member nope is not in scopes.json"], id="a-member-not-in-scopes-json"),
    pytest.param(doc_of(pair(members=(A.id,))), [f"scope {B.id}: in no unit"], id="a-scope-in-no-unit"),
    pytest.param(doc_of(pair(GOOD), pair(members=(A.id,))), [f"scope {A.id}: in several units"], id="a-scope-in-several-units"),
    pytest.param({"schemaVersion": 9, "app": "demo", "units": []}, ["schemaVersion 9"], id="another-schema-version"),
    pytest.param({"schemaVersion": 1, "app": "demo"}, ["app is not a string or units is not a list"], id="units-not-a-list"),
    pytest.param(shared_function_of_no_unit(), [f"unit {AB}: sharedFunction names gone, not a unit"], id="a-shared-function-of-no-unit"),
])
def test_validator(doc, problems):
    assert validate_units(doc, SCOPES) == problems


def test_without_the_parser_every_scope_is_a_unit_of_one(tmp_path):
    unread = [Scope(scope_id("demo", "A.java", "f", n, "E.getInstance"), "demo", "A.java", n, "E.getInstance", "f", 1, 90,
                    "Cipher", "X", "P", "explicit", lifecycle=Lifecycle.unsupported("parser_missing")) for n in (10, 20)]
    units = build_units("demo", unread, tmp_path)
    assert [len(u.members) for u in units] == [1, 1] and all(not u.links for u in units)
