"""Gate C on a reply of the wrong types: every field of a good reply swapped for each wrong type is a result, never a raise,
so the model gets its correction turn."""
import copy
import json

import pytest

from perfrepair.validation.parse.grouping_assign import parse_answer
from perfrepair.ai.review.job import ReviewJob
from perfrepair.ai.select.job import SelectJob
from perfrepair.validation.json_reply import check_reply

WRONG = ([], [[]], [{}], {}, {"a": 1}, 1, 1.5, True, None, "x")
ANSWER = {"group": "", "newGroup": {"id": "new-group", "description": "d"},
          "amend": [{"group": "a", "description": "d"}], "reason": "r"}


def paths(value, at=()):
    """The path of every value inside a reply, the reply's own fields and all they hold."""
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in children:
        yield (*at, key)
        yield from paths(child, (*at, key))


def swapped(doc, path, wrong):
    doc = copy.deepcopy(doc)
    held = doc
    for key in path[:-1]:
        held = held[key]
    held[path[-1]] = wrong
    return json.dumps(doc)


GATES = {
    "select": (lambda text: check_reply(text, SelectJob.submit_schema), {"option": "C1", "reason": "r"}),
    "review": (lambda text: check_reply(text, ReviewJob.submit_schema), {"verdict": "accept", "reason": "r"}),
    "assign": (parse_answer, ANSWER),
}


@pytest.mark.parametrize("gate", GATES)
def test_a_wrong_type_anywhere_in_a_reply_is_a_result_never_a_raise(gate):
    check, good = GATES[gate]
    for path in paths(good):
        for wrong in WRONG:
            decision, problems = check(swapped(good, path, wrong))
            assert (decision is None) == bool(problems), (path, wrong)


# id, the gate and a reply of a type the schema should forbid -> no decision and the problems for the retry
@pytest.mark.parametrize("check, reply, problems", [
    pytest.param(GATES["select"][0], {"option": ["C1"], "reason": "r"}, ["option is not a string"], id="select-option-a-list"),
    pytest.param(parse_answer, {"newGroup": {"id": 7, "description": "d"}, "reason": "r"},
                 ["newGroup is not an object of {id, description}"], id="assign-new-group-id-a-number"),
])
def test_the_types_a_schema_should_forbid_are_problems_for_the_retry(check, reply, problems):
    assert check(json.dumps(reply)) == (None, problems)
