"""The per-role token budget: under, over then prefiltered, over and stopped; the prefilter hides only what gate C refuses."""
import argparse
import json
from dataclasses import replace

import pytest
import yaml
from grouping_data import CHARTER, by_name
from helpers import QUIET
from testkit.flows.perf_repair.model import logged
from grouping_data import FAMILIES

from perfrepair.ai.parse.grouping_assign.kind import GroupingKind
from perfrepair.ai.runtime.agent import ScriptedConversations
from perfrepair.ai.runtime.engine.ask import Limits, ask
from perfrepair.ai.runtime.engine.budget import Budget, OverBudget, measure
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.gateway.spawn import spawn
from perfrepair.config.load import load
from perfrepair.dto.grouping_state import Group, Knowledge
from perfrepair.dto.prompt import TaskPrompt
from cryptobench.shared.catalogue.signature import CONVENTION, KNOWN, UNKNOWN, Component, Signature
from perfrepair.failure import reported
from perfrepair.inputs.table import GROUPING_ASSIGN
from perfrepair.log import attach
from perfrepair.log.read import read_events
from cryptobench.shared.stop.codes import CODES
from testkit.compare import Matches

KEY = "device.grouping.assign.budget"
MANY = 200


def scripted(answer, tokens=None, key=KEY):
    conversations = ScriptedConversations(answer)
    conversations.budget = None if tokens is None else Budget(key, tokens)
    return conversations


def sig(value, status=KNOWN):
    return Signature((Component("mode", value, status),))


def join(gid):
    return {"group": gid, "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "same"}


class Scene:
    """An item, and a family's groups with one member each: its fact agrees, contradicts, is unknown, assumed or absent."""

    def __init__(self, paths):
        self.kind = GroupingKind(paths, FAMILIES)
        self.item = next(i for i in self.kind.pending() if i.family == "cipher.secret")
        others = [i.id for i in self.kind.items() if i.id != self.item.id][:5]
        facts = {"same": sig("M1"), "other": sig("M2"), "unknown": sig("M2", UNKNOWN), "assumed": sig("M2", CONVENTION), "none": None}
        self.kind.profiles[self.item.id] = replace(self.kind.profiles[self.item.id], signature=sig("M1"))
        self.knowledge = Knowledge(groups={})
        for member, (gid, fact) in zip(others, facts.items()):
            self.kind.profiles[member] = replace(self.kind.profiles[member], signature=fact)
            self.knowledge.groups[gid] = Group("cipher.secret", gid * MANY, [member])

    def shown(self, message):
        return {g["id"] for g in yaml.safe_load(message.text)["groups"]}


@pytest.fixture
def scene(paths):
    return Scene(paths)


def test_under_budget_the_whole_message_goes_and_the_size_is_journalled(paths, tmp_path):
    attach()
    attach(tmp_path)
    decide(GroupingKind(paths, FAMILIES), CHARTER, scripted(by_name, 100000), paths.root, **QUIET)
    attempts = logged(paths.root, "grouping")
    turns = [t for a in attempts for t in a["turns"]]
    assert turns and all(t["promptTokens"] > len(CHARTER.system.text) // 4 for t in turns)
    assert all("narrowedFrom" not in a for a in attempts)


def test_the_size_is_the_system_prompt_plus_the_message_by_chars_over_four():
    assert measure(CHARTER.system, TaskPrompt("n", "x" * 8, "i")) == (len(CHARTER.system.text) + 8 + 3) // 4


def test_over_budget_assign_is_prefiltered_and_the_narrowed_message_is_sent(scene):
    whole = scene.kind.render(scene.item, scene.knowledge)
    narrow = scene.kind.narrowed(scene.item, scene.knowledge)
    budget = measure(CHARTER.system, narrow)
    assert budget < measure(CHARTER.system, whole)
    sent = []
    asked = ask(scripted(lambda m, *_: sent.append(m) or join("same"), budget), CHARTER, whole,
                lambda text: (json.loads(text), []), Limits(), narrow=lambda: narrow)
    assert sent == [narrow] and asked.narrowedFrom == measure(CHARTER.system, whole)
    assert asked.last.promptTokens == budget


def test_a_narrowed_decision_records_the_size_it_came_from(paths, tmp_path):
    attach()
    attach(tmp_path)
    kind = GroupingKind(paths, FAMILIES)
    conversations = scripted(by_name, measure(CHARTER.system, TaskPrompt("n", "x", "i")) + 2000)
    kind.render = lambda item, state: TaskPrompt("parse/grouping-assign", "x" * 100000, item.key)
    decide(kind, CHARTER, conversations, paths.root, limit=1, **QUIET)
    [attempt] = logged(paths.root, "grouping")
    assert attempt["narrowedFrom"] > attempt["turns"][0]["promptTokens"]


def no_signature(scene):
    scene.kind.profiles[scene.item.id] = replace(scene.kind.profiles[scene.item.id], signature=None)


# id, the scene's change, the message -> the groups it shows
@pytest.mark.parametrize("change, message, shown", [
    pytest.param(None, "narrowed", {"same", "unknown", "assumed", "none"}, id="the-prefilter-never-hides-a-group-whose-fact-is-unknown-or-assumed"),
    pytest.param(None, "render", {"same", "other", "unknown", "assumed", "none"}, id="the-whole-message-shows-every-group"),
    pytest.param(no_signature, "narrowed", {"same", "other", "unknown", "assumed", "none"}, id="an-item-with-no-signature-hides-nothing"),
])
def test_shown(scene, change, message, shown):
    if change:
        change(scene)
    assert scene.shown(getattr(scene.kind, message)(scene.item, scene.knowledge)) == shown


def test_every_group_the_prefilter_hides_is_a_join_gate_c_refuses(scene):
    k = scene.kind
    hidden = scene.shown(k.render(scene.item, scene.knowledge)) - scene.shown(k.narrowed(scene.item, scene.knowledge))
    assert {gid: k.check(scene.item, json.dumps(join(gid)), scene.knowledge) for gid in hidden} == {
        "other": (None, ["group 'other': member 3 has mode=M2, this item has mode=M1; create another group"])}


def stopped_decide(paths):
    conversations = scripted(by_name, 10)
    with pytest.raises(OverBudget) as e:
        decide(GroupingKind(paths, FAMILIES), CHARTER, conversations, paths.root, **QUIET)
    return e.value, conversations.started, len(list((paths.root / "outbox").glob("*/0*.json")))


def stopped_ask(paths):
    conversations = scripted(by_name, 1)
    with pytest.raises(OverBudget) as e:
        ask(conversations, CHARTER, TaskPrompt("n", "x" * 100, "i"), lambda t: (None, []), Limits())
    return e.value, conversations.started, 0


# id, the run over a small budget -> the stop's code and line, the conversations started, the records written
@pytest.mark.parametrize("run, stop", [
    pytest.param(stopped_decide, ("over_budget", Matches(
        r"over_budget: device\.grouping\.assign\.budget is 10, item cipher\.pair\|TypeC\|ALG-P/X\|P1 measures \d+ tokens by chars/4 "
        r"\(\d+ before the exact-fact prefilter\)"), 0, 0), id="still-over-after-the-prefilter-names-size-and-role-with-nothing-asked"),
    pytest.param(stopped_ask, ("over_budget", Matches(r"over_budget: device\.grouping\.assign\.budget is 1, item i measures \d+ tokens by chars/4"), 0, 0), id="a-direct-ask-is-checked-too"),
])
def test_over_budget(paths, run, stop):
    e, started, written = run(paths)
    assert (e.code, str(e), started, written) == stop and e.code in CODES


def test_a_raised_budget_resumes_where_the_stop_left_off(paths):
    with pytest.raises(OverBudget):
        decide(GroupingKind(paths, FAMILIES), CHARTER, scripted(by_name, 10), paths.root, **QUIET)
    knowledge = decide(GroupingKind(paths, FAMILIES), CHARTER, scripted(by_name, 100000), paths.root, **QUIET)
    assert knowledge.version == len(GroupingKind(paths, FAMILIES).pending())


def spawned(settings):
    args = argparse.Namespace(agent="dry-run", auth=None, model=None, effort=None, agent_role=GROUPING_ASSIGN)
    return spawn(args, settings, ScriptedConversations(by_name))


def test_spawn_hands_the_engine_the_roles_budget_and_a_stop_is_one_coded_line(tmp_path, capsys):
    assert spawned(load(None, {}, {})).budget == Budget(GROUPING_ASSIGN.budget_row.key, GROUPING_ASSIGN.budget)
    config = tmp_path / "c.yaml"
    config.write_text("device: {grouping: {assign: {budget: 1}}}\n")
    conversations = spawned(load(config, {}, {}))
    assert reported(lambda: ask(conversations, CHARTER, TaskPrompt("n", "x", "i"), lambda t: (None, []), Limits())) == 78
    assert capsys.readouterr().err.splitlines()[-1].startswith(
        "error: over_budget: device.grouping.assign.budget is 1, item i measures ")
