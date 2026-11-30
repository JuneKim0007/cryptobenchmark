from dataclasses import replace

import pytest
from grouping_data import by_name
from helpers import QUIET
from testkit.flows.perf_repair.model import LIBRARY
from grouping_data import FAMILIES
from grouping_data import screen

from cryptobench.shared.paths import AppTree, RunTree, app_dir
from perfrepair.dto.site import SITES_SCHEMA_VERSION
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from testkit.fakes.transport import transport
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.device.used import used_set, write_used
from cryptobench.shared.catalogue.grouping import profiles_document, read_profiles
from cryptobench.shared.catalogue.signature import Component, Signature
from perfrepair.dto.used import UsedItem, UsedSet
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from perfrepair.grouping.report.checks import report
from cryptobench.shared.errors.validation import ValidationFailed
from perfrepair.validation.used import validate_used

S_M1_P1, S_M1_P2, RAW, PAIR, PASSWORD, H1 = ("TypeC|ALG-S/M1|P1", "TypeC|ALG-S/M1|P2", "TypeC|ALG-RAW|P1",
                                             "TypeC|ALG-P/X|P1", "TypeC|PASSWORD-ALG|P2", "TypeD|H1|P1")


def site(qualified):
    engine_type, name, provider = qualified.split("|")
    return {"engineType": engine_type, "resolvedAlgorithm": name, "resolvedProvider": provider}


def app(paths, name, *qualified, unresolved=0):
    folder = app_dir(paths.root.parent, name)
    folder.mkdir(exist_ok=True)
    sites = [site(q) for q in qualified] + [{"engineType": "TypeC", "resolvedAlgorithm": None, "resolvedProvider": None}] * unresolved
    write_json(AppTree.at(folder).sites, {"schemaVersion": SITES_SCHEMA_VERSION, "sites": sites})
    return name


def via(used):
    return {u.item: u.via for u in used.items}


def assign(paths):
    kind = GroupingKind(paths, FAMILIES)
    agent = transport(by_name)
    decide(kind, charter(LIBRARY), agent, paths.root, **QUIET)
    return agent.started


def apart(paths):
    profiles = read_profiles(read_json(paths.profiles))
    for n, value in ((2, "raw"), (3, "s")):
        profiles[n] = replace(profiles[n], signature=Signature((Component("name", value),)))
    write_json(paths.profiles, profiles_document(profiles))


# id, the folder's change, the app's sites (the resolved and how many unresolved) -> each used item's via, and a1's sites, matched, device items
@pytest.mark.parametrize("change, sites, read", [
    pytest.param(screen, ((S_M1_P1,), 2), ({S_M1_P1: "site", S_M1_P2: "group", RAW: "upgrade"}, (3, 1, 6)),
                 id="a-site-brings-its-code-group-and-nothing-else"),
    pytest.param(None, ((S_M1_P1,), 0), ({S_M1_P1: "site", S_M1_P2: "candidate", RAW: "candidate"}, (1, 1, 6)),
                 id="an-item-with-no-record-brings-the-askable-items-of-its-family-it-could-join"),
    pytest.param(apart, ((S_M1_P1,), 0), ({S_M1_P1: "site", S_M1_P2: "candidate"}, (1, 1, 6)),
                 id="a-known-component-both-sides-differ-on-keeps-an-item-out"),
])
def test_used_set(paths, change, sites, read):
    if change:
        change(paths)
    used = used_set(paths.root.parent, [app(paths, "a1", *sites[0], unresolved=sites[1])])
    assert (via(used), (used.apps["a1"].sites, used.apps["a1"].matched, used.deviceItems)) == read


def test_used_json_narrows_what_is_asked_and_the_rest_is_not_used_never_dropped(paths):
    write_used(paths.root.parent, [app(paths, "a1", S_M1_P1)])
    assert assign(paths) == 3
    doc = report(paths, FAMILIES)
    assert doc["notUsed"] == [1, 5, 6] and doc["dropped"] == []


def test_a_new_target_asks_only_its_new_items_and_a_removed_one_keeps_its_groups(paths):
    write_used(paths.root.parent, [app(paths, "a1", S_M1_P1)])
    assign(paths)
    kept = {e["qualified"]: e["group"] for e in report(paths, FAMILIES)["items"].values() if e["group"]}
    write_used(paths.root.parent, ["a1", app(paths, "a2", H1)])
    assert assign(paths) == 1
    write_used(paths.root.parent, ["a2"])
    assert assign(paths) == 0
    doc = report(paths, FAMILIES)
    assert {q: g for q, g in ((e["qualified"], e["group"]) for e in doc["items"].values()) if q in kept} == kept
    assert doc["notUsed"] == [1, 6]


def test_without_used_json_every_askable_item_is_asked_and_no_not_used_list(paths):
    assert assign(paths) == 6 and "notUsed" not in report(paths, FAMILIES)


def test_the_validator_names_a_foreign_item_and_an_unlisted_app():
    used = UsedSet(1, {}, (UsedItem("T|X|P", "site", ("ghost",)), UsedItem("T|X|P", "odd", ())))
    assert validate_used(used, {"T|Y|P"}) == [
        "item T|X|P: listed 2 times", "item T|X|P: not in items.json", "item T|X|P: app ghost is not listed", "item T|X|P: not in items.json",
        "item T|X|P: via 'odd' is not one of ['site', 'group', 'candidate', 'upgrade']", "item T|X|P: no app needs it"]


def test_write_used_refuses_what_its_validator_refuses(paths, monkeypatch):
    monkeypatch.setattr("perfrepair.device.used.validate_used", lambda *_: ["bad"])
    with pytest.raises(ValidationFailed):
        write_used(paths.root.parent, [app(paths, "a1", S_M1_P1)])
    assert not (RunTree(paths.root.parent).used).exists()
