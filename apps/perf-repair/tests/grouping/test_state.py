import pytest
from grouping_data import FAMILIES

from cryptobench.shared.catalogue.grouping import Item
from perfrepair.dto.decision import OutboxRecord
from perfrepair.dto.grouping_state import Amendment, Answer, Knowledge
from perfrepair.ai.parse.grouping_assign.state import apply, cursor
from perfrepair.validation.parse.grouping_assign import SLUG, parse_answer, validate_answer
from perfrepair.validation.grouping.knowledge import validate_knowledge

ITEMS = [Item(1, "TypeC", "A/M1", "P1", "cipher.secret"), Item(2, "TypeC", "A/M1", "P2", "cipher.secret"),
         Item(3, "TypeC", "B/M2", "P1", "cipher.secret"), Item(4, "TypeD", "H", "P1", "digest.none")]
BY_ID = {i.id: i for i in ITEMS}


def new(gid, text="one function"):
    return Answer(newGroupId=gid, newGroupDescription=text, reason="first of its kind")


def join(gid, amend=()):
    return Answer(group=gid, amend=amend, reason="same function")


def record(seq, item, answer=None, problems=()):
    return OutboxRecord(seq, BY_ID[item].key, "dropped" if answer is None else "decided", 1, 1,
                        answer.to_json() if answer else None, problems)


RECORDS = [record(1, 1, new("a-m1")), record(2, 2, join("a-m1", (Amendment("a-m1", "refined"),))), record(3, 3)]


def project(records, by_id):
    k = Knowledge()
    for r in records:
        apply(k, r, next(i for i in by_id.values() if i.key == r.item))
    return k


def test_projection_and_cursor():
    k = project(RECORDS, BY_ID)
    assert k.groups["a-m1"].members == [1, 2] and k.groups["a-m1"].description == "refined"
    assert k.dropped == [3] and k.version == 3
    c = cursor(ITEMS, RECORDS)
    assert (c.next, c.decided, c.dropped, c.knowledgeVersion) == (4, 2, 1, 3)
    assert cursor(ITEMS, RECORDS + [record(4, 4, new("h"))]).next is None


def test_knowledge_structure_is_checked():
    k = project(RECORDS, BY_ID)
    assert validate_knowledge(k, BY_ID, FAMILIES) == []
    k.groups["a-m1"].members.append(4)
    assert any("member 4 is in family digest.none" in p for p in validate_knowledge(k, BY_ID, FAMILIES))


# id, the answer and the item it answers (index into ITEMS), with a-m1 holding item 1 -> the broken rules
@pytest.mark.parametrize("answer, item, problems", [
    pytest.param(Answer(reason="r"), 2, ["give exactly one of group (join) or newGroup.id (create)"], id="neither-group-nor-new"),
    pytest.param(Answer(group="a-m1", newGroupId="x", newGroupDescription="d", reason="r"), 2,
                 ["give exactly one of group (join) or newGroup.id (create)", f"newGroup.id 'x' must match {SLUG.pattern}"],
                 id="both-group-and-new"),
    pytest.param(join("nope"), 2, ["group 'nope' is not a group of family cipher.secret (its groups: ['a-m1'])"],
                 id="not-a-group-of-the-family"),
    pytest.param(new("Bad Id"), 2, [f"newGroup.id 'Bad Id' must match {SLUG.pattern}"], id="not-a-slug"),
    pytest.param(new("a-m1"), 2, ["newGroup.id 'a-m1' already exists; join it or choose another id"], id="already-exists"),
    pytest.param(new("cipher.secret"), 2, ["newGroup.id 'cipher.secret' is a family id"], id="a-family-id"),
    pytest.param(new("ok-id", text=""), 2, ["newGroup: description is empty"], id="empty-description"),
    pytest.param(new("ok-id", text="x" * 401), 2, ["newGroup: description is 401 characters, more than 400"], id="long-description"),
    pytest.param(join("a-m1", (Amendment("a-m1", "a"), Amendment("a-m1", "b"))), 2, ["amend names a group twice"],
                 id="amends-a-group-twice"),
    pytest.param(Answer(group="a-m1", reason=""), 2, ["reason is empty"], id="empty-reason"),
    pytest.param(join("a-m1"), 3,
                 ["group 'a-m1' is not a group of family digest.none; it is of family cipher.secret, never compared with this item's "
                  "(its groups: none yet)"], id="crosses-families"),
    pytest.param(join("a-m1"), 0, ["item 1 is already decided"], id="redecides"),
    pytest.param(join("a-m1"), 2, [], id="a-good-join"),
])
def test_validate_answer(answer, item, problems):
    assert validate_answer(answer, ITEMS[item], project(RECORDS[:1], BY_ID), FAMILIES) == problems


# id, the reply -> the parsed group (None: refused) and the problems
@pytest.mark.parametrize("reply, group, problems", [
    pytest.param("nope", None, ["reply is not JSON: Expecting value: line 1 column 1 (char 0)"], id="not-json"),
    pytest.param('{"group": "x", "amend": [1], "reason": "r"}', None, ["amend is not a list of {group, description}"],
                 id="amend-not-a-list-of-objects"),
    pytest.param('{"group": " a-m1 ", "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "r"}', "a-m1", [], id="trimmed"),
])
def test_parse_answer(reply, group, problems):
    answer, found = parse_answer(reply)
    assert (answer and answer.group, found) == (group, problems)
