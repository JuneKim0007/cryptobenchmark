import dataclasses
from dataclasses import dataclass, field
import re
import shutil
from pathlib import Path

import pytest
import yaml
from perfrepair.dto.lifecycle import Step
from perfrepair.dto.site import SCOPES_SCHEMA_VERSION
from perfrepair.dto.site import Scope
from perfrepair.dto.unit import Link, Unit
from cryptobench.shared.document.json_dump import write_json
from perfrepair.scope.build import build_scopes
from perfrepair.scope.units.build import build_units
from perfrepair.validation.finding import BLOCKING, UNDECIDED
from perfrepair.validation.invariants import app_gate, run_invariants
from perfrepair.validation.scoping import invariants as inv
from perfrepair.validation.scoping.source import Sources

F = Path(__file__).parent / "fixtures" / "scoping"


@dataclass
class Tally:
    right: int = 0
    total: int = 0
    wrong: list[str] = field(default_factory=list)

    def line(self, name: str) -> str:
        return f"{name}: {self.right}/{self.total}" + (f" wrong: {'; '.join(self.wrong)}" if self.wrong else "")


def _rule(truth: dict) -> str:
    return truth.get("reason") or f"pattern {truth['pattern']}"


def pattern_accuracy(expected: dict[str, dict], read: dict[str, Scope | None]) -> dict[str, Tally]:
    """A site is right when its patternReason is the true reason, or, with no true reason, its pattern is the true one;
    a site the scoper left unscoped (None) is wrong."""
    out: dict[str, Tally] = {}
    for marker, truth in sorted(expected.items()):
        s, t = read[marker], out.setdefault(_rule(truth), Tally())
        ok = s is not None and (s.patternReason == truth["reason"] if truth.get("reason") else s.pattern == truth["pattern"])
        t.total += 1
        t.right += ok
        if not ok:
            said = "unscoped" if s is None else f"{s.patternReason} ({s.pattern})"
            t.wrong.append(f"{marker} read {said}" + (f", {truth['hard']}" if truth.get("hard") else ""))
    return out


def link_accuracy(expected: list[dict], read: dict[str, Scope | None], units: list[Unit]) -> dict[str, Tally]:
    """Per kind: the true links found, then every link the scoper made that is not true, counted as wrong."""
    marker = {s.id: m for m, s in read.items() if s is not None}
    made = {(k.kind, frozenset((marker.get(k.a), marker.get(k.b)))) for u in units for k in u.links}
    truth = {(e["kind"], frozenset((e["a"], e["b"]))) for e in expected}
    out: dict[str, Tally] = {}
    for kind, pair in sorted(truth | made, key=lambda x: (x[0], sorted(map(str, x[1])))):
        t = out.setdefault(kind, Tally())
        names = " ".join(sorted(map(str, pair)))
        if (kind, pair) in truth:
            t.total += 1
            t.right += (kind, pair) in made
            if (kind, pair) not in made:
                t.wrong.append(f"missed {names}")
        else:
            t.wrong.append(f"extra {names}")
    return out
CALL = re.compile(r"(\w+)\.getInstance\(\"([^\"]*)\"\)")
EXPECTED = yaml.safe_load((F / "expected.yaml").read_text())


def sites(file: str) -> dict[str, dict]:
    out = {}
    for n, text in enumerate((F / file).read_text().splitlines(), 1):
        marker = re.search(r"// site: (\w+)", text)
        if marker:
            m = CALL.search(text)
            out[marker.group(1)] = {"file": file, "line": n, "call": m.group(0), "engineType": m.group(1),
                                    "resolvedAlgorithm": m.group(2), "resolvedProvider": "P1", "resolution": "explicit"}
    return out


@pytest.fixture(scope="module")
def read(tmp_path_factory):
    pytest.importorskip("tree_sitter_java")
    pytest.importorskip("tree_sitter_kotlin")
    root = tmp_path_factory.mktemp("app")
    found = {}
    for file in ("Ledger.java", "Notary.kt"):
        shutil.copy(F / file, root / file)
        found |= sites(file)
    scopes = build_scopes("demo", root, list(found.values())).scopes
    at = {(s.file, s.line): s for s in scopes}
    by_marker = {m: at.get((site["file"], site["line"])) for m, site in found.items()}
    return by_marker, build_units("demo", scopes, root), Sources(root)


def test_accuracy_per_rule_over_the_known_answers(read, capsys):
    by_marker, units, _ = read
    patterns = pattern_accuracy(EXPECTED["sites"], by_marker)
    links = link_accuracy(EXPECTED["links"], by_marker, units)
    with capsys.disabled():
        print("\n" + "\n".join(t.line(n) for n, t in {**patterns, **links}.items()))
    # the scoper's wrong readings today, recorded as findings: a change to the scoper changes this list
    wrong = sorted(w.split(",")[0] for t in {**patterns, **links}.values() for w in t.wrong)
    assert wrong == sorted(SCOPER_WRONG)


# the scoper's wrong readings of these sources today; each is a finding, not a target to tune to
SCOPER_WRONG = [
    "j_lazy read unknown_default (notFixed)", "k_lazy_null read created_per_call (notFixed)", "k_lazy_delegate read unscoped",
    "j_reinit read held_in_field (fixed)", "k_reinit read unscoped",
    # the parameter rule: an encrypt and a decrypt taking keys from callers in one class, whether or not they pair
    "extra k_apply k_escape", "extra k_escape k_local",
]


def test_the_invariants_on_the_known_answers(read, capsys):
    by_marker, units, sources = read
    found = inv.scoping_invariants([s for s in by_marker.values() if s], units, sources, INIT_PER_CALL)
    marker = {s.id: m for m, s in by_marker.items() if s}
    with capsys.disabled():
        print("\n" + "\n".join(f"{v.severity} {v.invariant} {marker.get(v.subject.split()[-1], v.subject)}" for v in found))
    flagged = {marker.get(v.subject.split()[-1]) for v in found if v.severity == BLOCKING}
    assert flagged == EXPECTED_FLAGGED


# held_in_field_setup_once catches the re-init of an item whose fixed variant does not init per call;
# j_fresh's does, and the lazy caches and the parameter links pass every source rule
EXPECTED_FLAGGED = {"j_reinit"}


def scope(line, reason, *steps, call='Cipher.getInstance("ALG-A/X")', engine="Cipher"):
    from perfrepair.dto.lifecycle import Lifecycle
    from perfrepair.dto.site import Scope
    lc = Lifecycle("bounded", (), "local", tuple(Step(r, c, n, w) for r, c, n, w in steps))
    return Scope(f"s{line}", "demo", "Ledger.java", line, call, "f", 1, 200, engine, "ALG", "P1", "explicit",
                 lifecycle=lc, patternReason=reason, pattern="notFixed")


SRC = Sources(F)
INIT_PER_CALL = frozenset({("Cipher", "ALG-C/Z")})
LOCAL = scope(59, "created_per_call", ("configure", "init", 60, "same"), ("use", "doFinal", 61, "same"))


def fresh(class_name="FreshIv"):
    lines = (F / "Ledger.java").read_text().splitlines()
    start = lines.index(f"class {class_name} {{")
    site = next(n for n, text in enumerate(lines[start:], start + 1) if "Cipher.getInstance" in text)
    use = next(n for n, text in enumerate(lines[start:], start + 1) if "stream.doFinal" in text)
    return scope(site, "held_in_field", ("configure", "init", use - 1, "depth1"), ("use", "doFinal", use, "depth1"),
                 call='Cipher.getInstance("ALG-C/Z")')


def held(line, *steps):
    return scope(line, "held_in_field", *steps)


MAC_HELD = scope(13, "held_in_field", ("configure", "init", 14, "same"), ("use", "doFinal", 18, "depth1"), call='Mac.getInstance("ALG-M")',
                 engine="Mac")


# id, a source invariant, the scope it checks in Ledger.java and the items whose fixed variant inits per call -> the violations
# (invariant, severity, evidence)
@pytest.mark.parametrize("check, scoped, per_call, found", [
    pytest.param(inv.site_line_holds_call, LOCAL, None, [], id="the-cited-line-starts-the-call"),
    pytest.param(inv.site_line_holds_call, dataclasses.replace(LOCAL, line=60), None, [("site_line_holds_call", BLOCKING, ("Ledger.java:60", "line reads 'c.init(Cipher.ENCRYPT_MODE, key);'"))], id="a-cited-line-not-starting-the-call"),
    pytest.param(inv.created_per_call_one_function, LOCAL, None, [], id="created-per-call-used-in-its-function"),
    pytest.param(inv.created_per_call_one_function, scope(59, "created_per_call", ("use", "doFinal", 114, "depth1")), None, [("created_per_call_one_function", BLOCKING, ("Ledger.java:59", "no use inside once; uses at [114]"))],
                 id="created-per-call-used-elsewhere"),
    pytest.param(inv.created_per_call_one_function, scope(59, "created_per_call", ("use", "doFinal", 60, "same")), None, [("created_per_call_one_function", BLOCKING, ("Ledger.java:60", "line holds no doFinal call"))],
                 id="created-per-call-a-use-line-not-holding-it"),
    pytest.param(inv.held_in_field_setup_once, MAC_HELD, None, [], id="held-in-field-set-up-once"),
    pytest.param(inv.held_in_field_setup_once, held(28, ("configure", "init", 32, "depth1"), ("use", "doFinal", 33, "depth1")), None, [("held_in_field_setup_once", BLOCKING, ("Ledger.java:33", "function again also calls held.init"))],
                 id="held-in-field-set-up-in-the-using-method"),
    pytest.param(inv.held_in_field_setup_once, held(28, ("use", "doFinal", 31, "depth1")), None, [("held_in_field_setup_once", UNDECIDED, ("Ledger.java:28", "Ledger.java:31: no single receiver of doFinal in a function"))], id="held-in-field-cannot-tell"),
    pytest.param(inv.held_in_field_setup_once, dataclasses.replace(fresh(class_name="Rebuilt"), algorithm="ALG-C/Z"), INIT_PER_CALL, [("held_in_field_setup_once", BLOCKING, ("Ledger.java:153", "function next also calls Cipher.getInstance"))],
                 id="a-factory-call-in-the-using-method-blocks-even-when-the-fixed-variant-inits-per-call"),
])
def test_source_invariant(check, scoped, per_call, found):
    args = (per_call,) if per_call is not None else ()
    assert [(v.invariant, v.severity, v.evidence) for v in check(scoped, SRC.code("Ledger.java"), *args)] == found


def test_an_inverse_link_between_two_encrypting_sides_blocks():
    a = scope(112, "created_per_call", ("configure", "init", 113, "same"), ("use", "doFinal", 114, "same"), call='Cipher.getInstance("ALG-B/Y")')
    b = scope(118, "created_per_call", ("configure", "init", 119, "same"), ("use", "doFinal", 120, "same"), call='Cipher.getInstance("ALG-B/Y")')
    unit = Unit("u1", (a.id, b.id), (Link("inverse", a.id, b.id, (113,), (119,), "key"),))
    found = inv.inverse_link_sides(unit, {a.id: a, b.id: b}, SRC)
    assert [(v.invariant, v.severity) for v in found] == [("inverse_link_sides", BLOCKING)] and "['ENCRYPT']" in found[0].evidence[0]
    assert [v.severity for v in inv.inverse_link_sides(unit, {a.id: a, b.id: b}, Sources(None))] == [UNDECIDED]


def test_no_source_is_undecided_never_a_guess():
    assert [(v.invariant, v.severity) for v in inv.scoping_invariants([LOCAL], [], Sources(None))] == [("site_line_holds_call", UNDECIDED)]


def device_with(tmp_path, s, per_call):
    app = tmp_path / "device" / "demo"
    app.mkdir(parents=True)
    write_json(app / "app.json", {"root": str(F), "projectRoot": "."})
    doc = {"schemaVersion": SCOPES_SCHEMA_VERSION, "app": "demo", "scopes": [dataclasses.replace(s, algorithm="ALG-C/Z").to_json()]}
    write_json(app / "scopes.json", doc)
    row = {"type": "Cipher", "algorithm": "ALG-C/Z", "provider": "P1", "variant": "fixed", "perCall": per_call}
    write_json(tmp_path / "device" / "rows.json", {"schemaVersion": 2, "rows": [row]})
    return tmp_path / "device"


def test_a_re_init_is_accepted_when_the_fixed_variant_of_that_item_inits_per_call(tmp_path):
    device = device_with(tmp_path, fresh(), "initAndOperation")
    assert [v for v in run_invariants(device) if v.invariant == "held_in_field_setup_once"] == []
    assert [v for v in app_gate(device, "demo", F) if v.invariant == "held_in_field_setup_once"] == []


def test_a_re_init_still_blocks_when_the_fixed_variant_does_not_init_per_call(tmp_path):
    found = [v for v in run_invariants(device_with(tmp_path, fresh(), "operation")) if v.invariant != "inputs_present"]
    assert [(v.invariant, v.severity) for v in found] == [("held_in_field_setup_once", BLOCKING)]
    assert "stream.init" in found[0].evidence[1]


def test_the_app_gate_reads_the_source_from_the_root_the_guide_passes(tmp_path):
    device = device_with(tmp_path, fresh(), "operation")
    write_json(device / "demo" / "app.json", {"root": str(tmp_path / "moved"), "projectRoot": "."})
    assert [v.severity for v in run_invariants(device) if v.subject.startswith("scope")] == [UNDECIDED]
    assert [(v.invariant, v.severity) for v in app_gate(device, "demo", F) if v.subject.startswith("scope")] == [
        ("held_in_field_setup_once", BLOCKING)]
