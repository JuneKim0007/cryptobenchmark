import json
from dataclasses import replace

import pytest
from grouping_data import by_name, CHARTER, FAMILIES
from helpers import QUIET

from cryptobench.shared.catalogue.grouping import Item, Profile
from perfrepair.dto.grouping_state import Group, Knowledge
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.grouping.report.checks import report
from perfrepair.grouping.report.rules import check, common_key_sizes
from perfrepair.catalog.resolved import function_parameters
from perfrepair.ai.runtime.agent import ScriptedConversations
from cryptobench.shared.errors.validation import ValidationFailed
from perfrepair.validation.grouping.output import validate_output

ITEMS = {1: Item(1, "TypeC", "R/OAEP", "P1", "cipher.pair", "OAEP mgf1=SHA-1"),
         2: Item(2, "TypeC", "R/OAEP", "P2", "cipher.pair", "OAEP mgf1=SHA-256"),
         3: Item(3, "TypeC", "S/M", "P1", "cipher.secret"), 4: Item(4, "TypeC", "S/M", "P2", "cipher.secret"),
         5: Item(5, "TypeD", "H", "P1", "digest.none")}


def profile(runs=True, sizes=()):
    return Profile("pair", "measured", True, runs, preparedKeySizes=tuple(sizes))


PROFILES = {1: profile(sizes=(2048,)), 2: profile(sizes=(2048, 4096)), 3: profile(sizes=(128,)),
            4: profile(sizes=(256,)), 5: profile(runs=False)}
KNOWLEDGE = Knowledge(5, {"oaep": Group("cipher.pair", "rsa oaep", [1, 2]), "sym": Group("cipher.secret", "s", [3, 4]),
                          "h": Group("digest.none", "h", [5])}, [])


SPELLED = {1: Item(1, "TypeC", "R/OAEP", "P1", "cipher.pair", "digest=SHA1 mgf1=SHA-1 labelBytes=0"),
           2: Item(2, "TypeC", "R/OAEP", "P2", "cipher.pair", "digest=sha-1 mgf1=SHA1 iv=16B")}


# id, the knowledge and its items -> each finding (kind, group, severity, items) the static data proves
@pytest.mark.parametrize("knowledge, items, findings", [
    pytest.param(KNOWLEDGE, ITEMS, [("resolved_parameters_differ", "oaep", "error", (1, 2)),
                                    ("no_common_key_size", "sym", "warning", (3, 4)), ("no_runnable_member", "h", "warning", (5,)),
                                    ("singleton", "h", "info", (5,))], id="what-static-data-proves"),
    pytest.param(Knowledge(5, {"oaep": Group("cipher.pair", "x", [1, 2])}, [3]), ITEMS,
                 [("resolved_parameters_differ", "oaep", "error", (1, 2)), ("dropped", None, "error", (3,))],
                 id="a-dropped-item-is-an-error"),
    pytest.param(Knowledge(2, {"oaep": Group("cipher.pair", "x", [1, 2])}, []), SPELLED, [],
                 id="two-spellings-of-one-digest-are-not-parameters-differing"),
])
def test_check(knowledge, items, findings):
    assert [(f.kind, f.group, f.severity, f.items) for f in check(knowledge, items, PROFILES)] == findings


def test_common_key_sizes():
    assert common_key_sizes([1, 2], PROFILES) == [2048]


def test_spelled_parameters_resolve_to_one():
    assert function_parameters(SPELLED[1].resolved) == function_parameters(SPELLED[2].resolved) == (("digest", "SHA-1"), ("mgf1", "SHA-1"))
    assert function_parameters("digest=NOT-CATALOGUED") == (("digest", "NOT-CATALOGUED"),)


def test_report_writes_validated_checks_and_groups(paths):
    decide(GroupingKind(paths, FAMILIES), CHARTER, ScriptedConversations(by_name), paths.root, **QUIET)
    document = report(paths, FAMILIES)
    assert json.loads(paths.groups.read_text()) == document
    assert {g["id"] for g in document["groups"]} >= {"alg-s-m1"}
    shared = next(g for g in document["groups"] if g["id"] == "alg-s-m1")
    assert shared["members"] == [3, 4] and shared["runnable"] == [3, 4]
    assert document["items"]["3"]["group"] == "alg-s-m1"
    assert "counts" in json.loads(paths.checks.read_text())


def test_report_refuses_an_unfinished_grouping(paths):
    from perfrepair.dto.grouping_state import Knowledge as K
    from cryptobench.shared.document.json_dump import write_json
    write_json(paths.knowledge, K().to_json())
    with pytest.raises(ValidationFailed, match="not decided yet"):
        report(paths, FAMILIES)


def test_output_validator_names_inconsistencies():
    doc = {"schemaVersion": 1, "families": {"cipher.pair": "x"},
           "groups": [{"id": "a", "family": "cipher.pair", "members": [1, 2]}, {"id": "b", "family": "cipher.secret", "members": [2]}],
           "items": {"1": {"qualified": ITEMS[1].qualified, "group": "a"}}, "dropped": [{"item": 1, "problems": []}]}
    assert validate_output(doc, ITEMS) == ["schemaVersion 1 is not 3", "item 2: in 2 groups", "item 1: grouped and dropped",
                                           "item 3: neither grouped nor dropped", "item 4: neither grouped nor dropped",
                                           "item 5: neither grouped nor dropped", "no interop section; rerun grouping report",
                                           "items index differs from items.json", "group b: family cipher.secret is not listed"]


def test_report_reads_the_active_outbox_only(paths):
    changed = replace(CHARTER, schema={**CHARTER.schema, "title": "v2"})
    decide(GroupingKind(paths, FAMILIES), CHARTER, ScriptedConversations(by_name), paths.root, limit=2, **QUIET)
    decide(GroupingKind(paths, FAMILIES), changed, ScriptedConversations(by_name), paths.root, **QUIET)
    assert report(paths, FAMILIES)["groups"]
    (paths.root / "outbox" / "active").write_text(CHARTER.fingerprint + "\n")
    with pytest.raises(ValidationFailed, match="not decided yet"):
        report(paths, FAMILIES)
