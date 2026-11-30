"""The grouping invariants on the recorded emulator run: one table of (edit, invariant) -> the findings and the evidence line a row
names; the folder-level reader over missing inputs; the command's exit."""
import copy
import shutil
from pathlib import Path

import pytest
from cryptobench.shared.document.json_dump import write_json
from perfrepair.validation.finding import ADVISORY, BLOCKING, UNDECIDED
from perfrepair.validation.grouping import invariants as inv
from perfrepair.validation.invariants import load_grouping, run_invariants
from perfrepair.validation.invariants.__main__ import main
from testkit.compare import Matches

EMU = Path(__file__).parent / "fixtures" / "invariants" / "emu-api30"
DIGEST = "code_d3c08f376c"


def group(g, gid):
    return next(x for x in g.groups["groups"] if x["id"] == gid)


def check(kind, gid, detail):
    return lambda g: g.checks.append({"kind": kind, "group": gid, "detail": detail, "items": []})


def renamed_function(g):
    member = str(group(g, DIGEST)["members"][0])
    next(c for c in g.profiles[member]["signature"]["components"] if c["name"] == "function")["value"] = "OTHER"


def split(g):
    x = group(g, DIGEST)
    moved = x["members"].pop()
    g.groups["groups"].append({**x, "id": "digest-split", "members": [moved], "runnable": []})
    g.groups["items"][str(moved)]["group"] = "digest-split"
    return g


def split_with_changed_input(g):
    other = split(copy.deepcopy(g))
    moved = str(group(other, "digest-split")["members"][0])
    other.profiles[moved]["runs"] = not other.profiles[moved]["runs"]
    return other


def screened(gid, *statuses):
    """gid's members screened with statuses in turn, the last kept."""
    def edit(g):
        for n, m in enumerate(group(g, gid)["members"]):
            g.groups["items"][str(m)]["screen"] = statuses[min(n, len(statuses) - 1)]
    return edit


def offering(g, gid):
    item = g.groups["items"][str(group(g, gid)["members"][0])]["qualified"]
    return {"app": {"dossiers": [{"scope": {"id": "s1"}, "current": "x", "options": [{"alias": "R1", "item": item}]}]}}


def option(item):
    return {"app": {"dossiers": [{"scope": {"id": "s1"}, "current": "KeyGenerator|AES|AndroidOpenSSL", "options": [{"alias": "R1", "item": item}]}]}}


def interop_checked(g):
    g.groups["interop"] = {"status": "checked", "pairs": []}


KEYGEN = ["group aes-keygen", "group aes-keygen-exportable", "group rsa-keypair-gen"]
UNKNOWN = "KeyGenerator|AES|AndroidKeyStore keyContract unknown, key component unknown"

# id, the edit to the loaded run, the invariant read (g -> findings), the invariant named -> (subject, severity) found, and the
# evidence line of (subject, line) a row names
ROWS = [
    ("the-emulator-run-fails-both-mixed-generator-groups-and-the-all-unknown-one", None, lambda g: inv.key_contract_agrees(g, {}),
     "key_contract_agrees", [(s, BLOCKING) for s in KEYGEN], ("group aes-keygen", UNKNOWN)),
    ("mixed-contracts-come-from-report-s-own-finding", check("key_contract_differs", DIGEST, "members hold both"),
     lambda g: inv.key_contract_agrees(g, {}), "key_contract_agrees", [(s, BLOCKING) for s in sorted([*KEYGEN, f"group {DIGEST}"])], None),
    ("the-recorded-signatures-agree", None, inv.signature_agrees, "signature_agrees", [], None),
    ("a-component-two-members-know-differently-breaks-the-signature", renamed_function, inv.signature_agrees, "signature_agrees",
     [(f"group {DIGEST}", BLOCKING)], (f"group {DIGEST}", Matches(r"function=OTHER.*"))),
    ("resolved-parameters-differ-blocks", check("resolved_parameters_differ", DIGEST, "SHA-1 | SHA-256"), inv.signature_agrees,
     "signature_agrees", [(f"group {DIGEST}", BLOCKING)], None),
    ("an-option-from-a-group-with-no-runnable-member-blocks", None, lambda g: inv.no_runnable_no_options(g, option("KeyGenerator|AES|BC")),
     "no_runnable_no_options", [("app scope s1", BLOCKING)], ("app scope s1", "group aes-keygen has no runnable member")),
    ("an-option-from-a-runnable-group-passes", None, lambda g: inv.no_runnable_no_options(g, option("KeyGenerator|AES|BundledConscrypt")),
     "no_runnable_no_options", [], None),
    ("interop-not-run-is-advisory", None, inv.interop_not_run, "interop_not_run",
     [(s, ADVISORY) for s in ["group aes-keygen-exportable", f"group {DIGEST}"]], None),
    ("interop-is-silent-once-checked", interop_checked, inv.interop_not_run, "interop_not_run", [], None),
    ("one-name-in-one-group-is-no-split", None, inv.algorithm_split, "algorithm_split", [], None),
    ("one-name-in-two-groups-with-equal-facts-is-an-advisory-split", split, inv.algorithm_split, "algorithm_split",
     [("digest.none SHA-256", ADVISORY)], None),
    ("the-same-input-in-two-runs-gives-the-same-groups", None, lambda g: inv.grouping_stable(g, load_grouping(EMU)), "grouping_stable",
     [], None),
    ("a-split-of-the-same-input-is-unstable", None, lambda g: inv.grouping_stable(g, split(load_grouping(EMU))), "grouping_stable",
     [(f"MessageDigest|SHA-256|{p} and MessageDigest|SHA-256|BundledConscrypt", BLOCKING) for p in ("AndroidOpenSSL", "BC")], None),
    ("an-input-that-changed-is-not-compared", None, lambda g: inv.grouping_stable(g, split_with_changed_input(load_grouping(EMU))),
     "grouping_stable", [], None),
    ("a-group-every-member-screened-out-and-offered-nowhere-is-exempt",
     lambda g: (screened("aes-keygen", "broken")(g), check("key_contract_differs", "aes-keygen", "members hold both")(g)),
     lambda g: inv.grouping_invariants(g, {}), "key_contract_agrees", [(s, BLOCKING) for s in KEYGEN[1:]], None),
    ("a-screened-out-group-a-dossier-offers-still-answers", screened("aes-keygen", "broken"),
     lambda g: inv.key_contract_agrees(g, offering(g, "aes-keygen")), "key_contract_agrees", [(s, BLOCKING) for s in KEYGEN], None),
    ("one-member-not-screened-out-keeps-the-group", screened("aes-keygen", "broken", "accepted"),
     lambda g: inv.key_contract_agrees(g, {}), "key_contract_agrees", [(s, BLOCKING) for s in KEYGEN], None),
]


@pytest.mark.parametrize("edit, read, invariant, found, evidence", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_invariant(edit, read, invariant, found, evidence):
    g = load_grouping(EMU)
    if edit:
        edit(g)
    findings = read(g)
    assert sorted((v.subject, v.severity) for v in findings if v.invariant == invariant) == found
    if evidence:
        subject, line = evidence
        lines = next(v.evidence for v in findings if v.subject == subject)
        assert next((e for e in lines if e == line), lines) == line


def bare(tmp_path):
    app = tmp_path / "d" / "demo"
    app.mkdir(parents=True)
    write_json(app / "app.json", {"root": str(tmp_path), "projectRoot": "."})


def emu_without(*names):
    def make(tmp_path):
        shutil.copytree(EMU, tmp_path / "d")
        for name in names:
            (tmp_path / "d" / "grouping" / name).unlink()
    return make


# id, the device folder -> the invariants run and their severities, and the files each undecided one names
@pytest.mark.parametrize("make, ran, undecided", [
    pytest.param(bare, {("inputs_present", UNDECIDED)}, ["checks.json", "groups.json", "profiles.json", "scopes.json"],
                 id="an-absent-input-is-undecided-never-a-silent-pass"),
    pytest.param(emu_without("checks.json"), {("inputs_present", UNDECIDED), ("key_contract_agrees", BLOCKING), ("interop_not_run", ADVISORY)},
                 ["checks.json"], id="one-absent-input-is-named"),
    pytest.param(emu_without(), {("key_contract_agrees", BLOCKING), ("interop_not_run", ADVISORY)}, [],
                 id="a-device-folder-with-no-apps-is-read"),
])
def test_run_invariants(tmp_path, make, ran, undecided):
    make(tmp_path)
    found = run_invariants(tmp_path / "d")
    assert {(v.invariant, v.severity) for v in found} == ran
    assert sorted(Path(v.evidence[0]).name for v in found if v.severity == UNDECIDED) == undecided


def test_the_command_exits_1_on_the_emulator_run(capsys):
    assert main([str(EMU)]) == 1
    assert "blocking key_contract_agrees group aes-keygen:" in capsys.readouterr().out
