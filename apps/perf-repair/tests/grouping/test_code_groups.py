"""Code-made groups: broken items grouped by their canonical key and never asked; screen changes after assign ask nothing."""
import json

import pytest
from grouping_data import BROKEN, FAMILIES, by_name, screen
from helpers import CATALOG, QUIET
from testkit.flows.perf_repair.model import LIBRARY

from cryptobench.shared.document.json_dump import write_json
from perfrepair.ai.parse.grouping_assign.kind import GroupingKind, charter
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.engine.outbox import active_fingerprint, active_outbox
from perfrepair.dto.grouping_state import Group, code_made
from perfrepair.dto.screen import Verdict, screen_document
from perfrepair.grouping.interop_plan import write_plan
from perfrepair.grouping.report.checks import report
from perfrepair.run_dir import built
from perfrepair.validation.grouping.output import validate_output
from perfrepair.validation.parse.grouping_assign import SLUG
from testkit.fakes.transport import transport
from testkit.flows.perf_repair.steps import Keep


def assign(paths):
    kind = GroupingKind(paths, FAMILIES)
    agent = transport(by_name)
    return decide(kind, charter(LIBRARY), agent, paths.root, **QUIET), agent


def code_groups_of(knowledge):
    return {gid: g.members for gid, g in knowledge.groups.items() if code_made(gid)}


class Assign:
    """One assign run; its (knowledge, agent) kept under name."""

    def __init__(self, name="last"):
        self.name = name


def screened(broken=BROKEN):
    return lambda paths: screen(paths, broken)


def unknown_status(paths):
    verdicts = {n: Verdict("broken", "r", "s", BROKEN[n]) if n in BROKEN else Verdict("unknown", "other reason", None, f"A{n}") for n in range(1, 7)}
    write_json(paths.screen, screen_document(verdicts, CATALOG, built(paths)))


FINGERPRINT = Keep("fingerprint", lambda paths: active_fingerprint(paths.root))


def asked_keys(paths):
    return sorted({r.item for r in active_outbox(paths.root).records()} & {GroupingKind(paths, FAMILIES).by_id[n].key for n in (3, 4, 6)})


# id, the steps (a screen.json write, an Assign, or a Keep), the read of (paths, kept), its value
FLOWS = [
    ("broken-items-are-grouped-by-code-per-canonical-key-and-never-asked", [screened(), Assign()],
     lambda p, k: (k["last"][1].started, len(active_outbox(p.root).records()), asked_keys(p), sorted(code_groups_of(k["last"][0]).values()),
                   [g for g in code_groups_of(k["last"][0]) if SLUG.match(g)], json.loads(p.cursor.read_text())["next"]),
     (3, 3, [], [[3, 4], [6]], [], None)),
    ("a-screen-change-after-assign-asks-nothing-and-reverting-restores-it",
     [screened({}), Assign("before"), FINGERPRINT, screened({6: "H1"}), Assign("after"), Keep("broken6", lambda p: report(p, FAMILIES)["items"]["6"]["screen"]),
      screened({}), Assign("reverted")],
     lambda p, k: (active_fingerprint(p.root), k["after"][1].started, list(code_groups_of(k["after"][0]).values()), k["broken6"],
                   k["reverted"][1].started, k["reverted"][0].to_json()),
     lambda k: (k["fingerprint"], 0, [[6]], "broken", 0, k["before"][0].to_json())),
    ("an-item-no-longer-screened-out-is-the-only-one-asked", [screened({6: "H1"}), Assign(), screened({}), Assign()],
     lambda p, k: k["last"][1].started, 1),
    ("a-status-change-that-asks-the-same-items-keeps-the-outbox", [screened(), Assign(), FINGERPRINT, unknown_status, Assign()],
     lambda p, k: (active_fingerprint(p.root), k["last"][1].started), lambda k: (k["fingerprint"], 0)),
    ("a-code-key-change-keeps-the-outbox-and-regroups-without-asking",
     [screened(), Assign(), FINGERPRINT, screened({**BROKEN, 4: "ALG-S/M2"}),
      Keep("reported", lambda p: sorted(g["members"] for g in report(p, FAMILIES)["groups"] if code_made(g["id"]))), Assign()],
     lambda p, k: (active_fingerprint(p.root), k["last"][1].started, sorted(code_groups_of(k["last"][0]).values()), k["reported"]),
     lambda k: (k["fingerprint"], 0, [[3], [4], [6]], [[3], [4], [6]])),
]


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_assign_across_screens(paths, steps, read, value):
    kept = {}
    for step in steps:
        if isinstance(step, Keep):
            kept[step.name] = step.read(paths)
        elif isinstance(step, Assign):
            kept[step.name] = kept["last"] = assign(paths)
        else:
            step(paths)
    assert read(paths, kept) == (value(kept) if callable(value) else value)


def test_without_screen_json_every_item_is_asked(paths):
    kind = GroupingKind(paths, FAMILIES)
    assert kind.pending() == kind.items() and kind.empty().groups == {}


def test_a_code_group_id_is_a_digest_of_its_key_not_of_the_run(paths):
    screen(paths)
    assert code_groups_of(GroupingKind(paths, FAMILIES).empty())["code_75600c15c9"] == [6]


def test_groups_json_carries_code_groups_and_each_items_screen(paths):
    screen(paths)
    assign(paths)
    document = report(paths, FAMILIES)
    assert {k: e["screen"] for k, e in document["items"].items()}["3"] == "broken"
    coded = [g for g in document["groups"] if code_made(g["id"])]
    assert sorted(g["members"] for g in coded) == [[3, 4], [6]]
    assert all(g["description"].startswith("Code-made group of one algorithm") for g in coded)
    assert [p.group for p in write_plan(paths)].count(next(g["id"] for g in coded if g["members"] == [3, 4])) == 1


def test_an_answer_may_not_join_or_amend_a_code_made_group(paths):
    screen(paths, {4: "ALG-S/M1"})
    kind = GroupingKind(paths, FAMILIES)
    knowledge = kind.empty()
    gid = next(iter(code_groups_of(knowledge)))
    join = json.dumps({"group": gid, "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "same"})
    amend = json.dumps({"group": "", "newGroup": {"id": "s", "description": "d" * 3}, "reason": "x",
                        "amend": [{"group": gid, "description": "changed"}]})
    assert "is not a group of family" in kind.check(kind.by_id[3], join, knowledge)[1][0]
    assert any("not a group of family" in p for p in kind.check(kind.by_id[3], amend, knowledge)[1])
    assert gid not in kind.render(kind.by_id[3], knowledge).text


def test_validate_output_holds_broken_items_to_their_code_groups(paths):
    screen(paths)
    assign(paths)
    document = report(paths, FAMILIES)
    kind = GroupingKind(paths, FAMILIES)
    gid = next(g["id"] for g in document["groups"] if g["members"] == [6])
    moved = json.loads(json.dumps(document))
    model = next(g for g in moved["groups"] if not code_made(g["id"]))
    moved["groups"] = [g for g in moved["groups"] if g["id"] != gid]
    model["members"].append(6)
    moved["items"]["6"]["group"] = model["id"]
    moved["items"]["1"]["screen"] = "unknown"
    problems = validate_output(moved, kind.by_id, kind.screen)
    assert f"item 6: screened broken, but in group {model['id']}; rerun assign" in problems
    assert f"group {gid}: code-made group missing" in problems
    assert "item 1: screen 'unknown', screen.json says 'accepted'" in problems
    assert validate_output(document, kind.by_id, kind.screen) == []


def test_a_code_made_group_must_be_the_one_screen_json_implies(paths):
    screen(paths)
    kind = GroupingKind(paths, FAMILIES)
    knowledge = kind.empty()
    gid = next(g for g, m in code_groups_of(knowledge).items() if m == [3, 4])
    knowledge.groups[gid].members.remove(4)
    knowledge.groups["code_0000000000"] = Group("cipher.secret", "x", [4])
    problems = kind.validate(knowledge, [])
    assert any(p.startswith(f"group {gid}: differs from the code-made group") for p in problems)
    assert "group code_0000000000: code-made, but screen.json makes no such group" in problems
