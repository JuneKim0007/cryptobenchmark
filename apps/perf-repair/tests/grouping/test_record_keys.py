"""Records name items by Item.key, so ids moving and items leaving replay correctly."""
from dataclasses import replace

import pytest
from grouping_data import by_name
from helpers import QUIET
from testkit.flows.perf_repair.model import LIBRARY
from grouping_data import FAMILIES

from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from testkit.fakes.transport import transport
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.engine.outbox import active_outbox
from cryptobench.shared.catalogue.grouping import Item, items_document, read_items, read_profiles, profiles_document
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import write_json
from perfrepair.grouping.report.checks import report
from perfrepair.validation.parse.grouping_assign import validate_answer
from perfrepair.dto.grouping_state import Answer
from testkit.flows.perf_repair.steps import Keep


def assign(paths, agent=None):
    agent = agent or transport(by_name)
    kind = GroupingKind(paths, FAMILIES)
    return decide(kind, charter(LIBRARY), agent, paths.root, **QUIET), agent


def renumber(paths, keep=lambda _: True):
    """items.json and profiles.json as a rebuild leaves them: the kept items numbered from 1."""
    items, profiles = read_items(read_json(paths.items)), read_profiles(read_json(paths.profiles))
    kept = [i for i in items if keep(i)]
    moved = [replace(i, id=n) for n, i in enumerate(kept, 1)]
    write_json(paths.items, items_document(moved))
    write_json(paths.profiles, profiles_document({m.id: profiles[i.id] for m, i in zip(moved, kept)}))


def members(knowledge, items):
    return sorted(sorted(items[m].qualified for m in g.members) for g in knowledge.groups.values())


class Assign:
    """A flow step: grouping assign, its (knowledge, agent) kept under name and "last"."""

    def __init__(self, name="last"):
        self.name = name


def by_id(paths):
    return GroupingKind(paths, FAMILIES).by_id


def first_item(paths):
    return GroupingKind(paths, FAMILIES).items()[0]


def without_first(paths, kept):
    first = kept["first"]
    return [g for g in ([q for q in group if q != first.qualified] for group in members(kept["before"][0], kept["by_id"])) if g]


def shared_group(paths, kept):
    gid, group = next((g, v) for g, v in kept["before"][0].groups.items() if len(v.members) > 1)
    return gid, kept["by_id"][group.members[0]], kept["by_id"][group.members[1]]


def unidentified_first(paths):
    doc = read_json(paths.items)
    target = doc["items"][0]
    target["family"] = "unidentified"
    write_json(paths.items, doc)
    profiles = read_profiles(read_json(paths.profiles))
    write_json(paths.profiles, profiles_document({**profiles, target["id"]: replace(profiles[target["id"]], keyKind="unknown")}))


def restore(paths, kept):
    write_json(paths.items, kept["full"][0])
    write_json(paths.profiles, kept["full"][1])


def no_h1(i):
    return i.name != "H1"


LEFT_H1 = {"alg-p-x", "alg-s-m1", "password-alg", "alg-raw"}
FIRST = [Assign("before"), Keep("by_id", lambda p, k: by_id(p)), Keep("first", lambda p, k: first_item(p))]

# id, the steps (an Assign, a Keep given paths and kept, or a change given paths and kept), the read of (paths, kept), its value given kept
FLOWS = [
    ("ids-moving-keep-each-answer-on-its-own-item-and-ask-nothing",
     [*FIRST, lambda p, k: renumber(p, keep=lambda i: i != k["first"]), Keep("moved", lambda p, k: by_id(p)[1].qualified), Assign()],
     lambda p, k: (k["first"].qualified, k["moved"], k["last"][1].started, members(k["last"][0], by_id(p))),
     lambda k: (k["by_id"][1].qualified, k["by_id"][2].qualified, 0, without_first(None, k))),
    ("an-item-that-left-is-in-no-group-and-a-group-it-alone-held-is-gone", [Assign(), lambda p, k: renumber(p, keep=no_h1), Assign()],
     lambda p, k: (k["last"][1].started, set(k["last"][0].groups), set(k["last"][0].retired),
                   [q for q in report(p, FAMILIES)["items"].values() if "H1" in q["qualified"]],
                   {g["id"] for g in read_json(p.groups)["groups"]}, set(read_json(p.knowledge)["groups"])),
     lambda k: (0, LEFT_H1, {"h1"}, [], LEFT_H1, LEFT_H1)),
    ("a-group-whose-creator-left-keeps-its-other-members",
     [*FIRST, Keep("shared", shared_group), lambda p, k: renumber(p, keep=lambda i: i != k["shared"][1]), Assign()],
     lambda p, k: (k["last"][1].started, [by_id(p)[m].qualified for m in k["last"][0].groups[k["shared"][0]].members]),
     lambda k: (0, [k["shared"][2].qualified])),
    ("an-item-that-comes-back-returns-to-its-group-with-no-call",
     [Assign("before"), Keep("full", lambda p, k: (read_json(p.items), read_json(p.profiles))), lambda p, k: renumber(p, keep=no_h1), Assign(),
      restore, Assign()],
     lambda p, k: (k["last"][1].started, k["last"][0].to_json()["groups"]), lambda k: (0, k["before"][0].to_json()["groups"])),
    ("a-new-family-for-a-name-is-a-new-question",
     [Assign(), lambda p, k: unidentified_first(p), Keep("records", lambda p, k: len(active_outbox(p.root).records())), Assign()],
     lambda p, k: [r.item.split("|")[0] for r in active_outbox(p.root).records()[k["records"]:]], lambda k: ["unidentified"]),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_flow(paths, steps, read, value):
    kept = {}
    for step in steps:
        if isinstance(step, Assign):
            kept[step.name] = kept["last"] = assign(paths)
        elif isinstance(step, Keep):
            kept[step.name] = step.read(paths, kept)
        else:
            step(paths, kept)
    assert read(paths, kept) == value(kept)


def test_an_answer_cannot_reuse_the_id_of_a_group_that_left(paths):
    assign(paths)
    renumber(paths, keep=no_h1)
    knowledge, _ = assign(paths)
    answer = Answer(newGroupId="h1", newGroupDescription="again", reason="r")
    assert validate_answer(answer, first_item(paths), knowledge, FAMILIES) == [
        "newGroup.id 'h1' already exists; join it or choose another id", "item 1 is already decided"]


def test_replay_of_a_numeric_record_is_a_coded_error():
    with pytest.raises(ValueError, match="^outbox_unkeyed: "):
        Item.from_key("3")
