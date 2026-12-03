"""The job template's guards and its tool scope: a sealed template, one surface per job, a charter of tools only, the tier ladder."""
import json
from dataclasses import replace

import pytest
from testkit.flows.perf_repair.model import LIBRARY

from cryptobench.shared.errors.failures import AgentFailed
from perfrepair.ai.attempt.escalate import next_tier
from perfrepair.ai.log.attempt_log import AttemptLog
from perfrepair.ai.log.where import Where
from perfrepair.ai.model.tier import Ladder, Tier
from perfrepair.ai.runtime.engine.budget import BudgetStop, OverBudget, SpendCapReached
from perfrepair.ai.runtime.gateway.spawn import Spawned
from perfrepair.ai.tools.catalogue_read import LIST_GROUPS, VIEW_FOR
from perfrepair.ai.tools.registry import Registry
from perfrepair.ai.tools.tool import Context
from perfrepair.dto.charter import charter_document
from testkit.fakes.transport import transport
from testkit.flows.label_engine import LADDER, Pick, spawned, submit


def job_of(cls, tmp_path):
    return cls(spawned(lambda *_: submit("red")), LIBRARY, AttemptLog(tmp_path, cls.name, Where("test", cls.name), echo=lambda _: None),
               Registry(), store=tmp_path / cls.name)


def overrides_run():
    class Sneaky(Pick):
        def run(self, limit=None):
            return 0


def overrides_review():
    class NoReview(Pick):
        def _review(self, item, submitted):
            return None, None


def assigned_later(tmp_path):
    class Later(Pick):
        name = "later"
    Later.run = lambda self, limit=None: 0
    job_of(Later, tmp_path)


def unsealed_parent(tmp_path):
    class Middle(Pick):
        def __init_subclass__(cls, **kw):
            pass

    class Leaf(Middle):
        name = "leaf"

        def _item(self, item):
            return None
    job_of(Leaf, tmp_path)


def instance_sets(tmp_path):
    job_of(Pick, tmp_path)._review = lambda *_: (None, None)


# id, the replacement, the refusal; no log is opened for a refused job
SEALED = [
    ("a-subclass-cannot-replace-the-template", lambda tmp: overrides_run(), "overrides run"),
    ("a-subclass-cannot-skip-the-reviewer", lambda tmp: overrides_review(), "overrides _review"),
    ("a-template-assigned-after-the-class-is-refused-at-instantiation", assigned_later, "replaces run"),
    ("a-parent-init-subclass-without-super-does-not-unseal-its-children", unsealed_parent, "replaces _item"),
    ("an-instance-cannot-replace-the-template", instance_sets, "sets _review"),
]


@pytest.mark.parametrize("replacement, refusal", [pytest.param(*row[1:], id=row[0]) for row in SEALED])
def test_sealed(tmp_path, replacement, refusal):
    with pytest.raises(TypeError, match=refusal):
        replacement(tmp_path)
    assert not (tmp_path / "log/ai/later.yaml").exists() and not (tmp_path / "log/ai/leaf.yaml").exists()


def test_a_job_cannot_call_another_jobs_tool(tmp_path):
    registry = Registry()
    log = AttemptLog(tmp_path, "pick", Where("test", "pick"))
    Pick(spawned(lambda *_: submit("red")), LIBRARY, log, registry)

    class Other(Pick):
        name = "other"
        submit_name = "choose"
    Other(spawned(lambda *_: submit("red")), LIBRARY, log, registry)
    tool, out = registry.call(Context("pick", "a"), "choose", {"colour": "red", "reason": "r"})
    assert tool is None and not out.ok and out.text.startswith("unknown tool 'choose'")
    assert [d["name"] for d in registry.surface("pick")] == ["view_for", "what_is", "list_groups", "get_group", "submit"]


def test_the_charter_hashes_the_tools_and_never_the_model_or_tier(tmp_path):
    j = job_of(Pick, tmp_path)
    assert len(j.charter.tools) == 5 and "small" not in json.dumps(charter_document(j.charter))
    assert replace(j.charter, tools=j.charter.tools[:-1]).fingerprint != j.charter.fingerprint


def test_next_tier_climbs_models_never_efforts_then_stops():
    ladder = Ladder(("h", "s", "o"))
    assert next_tier(Tier("g", "h", "low"), ladder) == Tier("g", "s", "low")
    assert next_tier(Tier("g", "o", "low"), ladder) is None and next_tier(Tier("g", None, None), Ladder()) is None


def test_the_catalogue_reads_wrap_the_views_and_say_a_coded_problem():
    assert '"id"' in LIST_GROUPS.run({}, Context("x", "y")).text
    missing = VIEW_FOR.run({"identifier": "NoSuchAlgorithm"}, Context("x", "y"))
    assert not missing.ok and missing.text.startswith("algorithm_unknown: ")


@pytest.mark.parametrize("stop, halts", [(OverBudget, False), (SpendCapReached, True)])
def test_a_budget_stop_halts_by_its_class(stop, halts):
    e = stop("over_budget: x")
    assert (e.code, e.halts, isinstance(e, BudgetStop), isinstance(e, (AgentFailed, ValueError))) == ("over_budget", halts, True, False)


def test_a_command_spawns_one_client_per_tier():
    made = []

    def at(tier):
        made.append(tier.model)
        return transport(submit("red"))
    small = Tier("scripted", "small", "low")
    s = Spawned(at(small), small, None, at, LADDER)
    big = next_tier(small, LADDER)
    assert s.at(big) is s.at(big) and s.at(big).at(small) is s and made == ["small", "big"]
