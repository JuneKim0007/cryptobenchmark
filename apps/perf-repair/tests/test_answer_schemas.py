import copy
import re

import pytest

from perfrepair.ai.parse.algorithm_classify.schema import SCHEMA as CLASSIFY
from perfrepair.ai.parse.grouping_assign.schema import SCHEMA as ASSIGN
from perfrepair.ai.runtime.gateway.claude_api import API_UNSUPPORTED, api_schema
from perfrepair.ai.review.job import ReviewJob
from perfrepair.ai.select.job import SelectJob
from perfrepair.validation.answer_text import NOT_BLANK
from perfrepair.validation.parse.grouping_assign import MAX_DESCRIPTION, SLUG

# What the role schemas may send the Messages API; a new keyword is checked against the API before it joins this.
API_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum"}
SCHEMAS = {"assign": ASSIGN, "select": SelectJob.submit_schema, "review": ReviewJob.submit_schema, "classify": CLASSIFY}


def nodes(node):
    yield node
    for child in node.get("properties", {}).values():
        yield from nodes(child)
    if isinstance(node.get("items"), dict):
        yield from nodes(node["items"])


def matches(node, text):
    return re.search(node["pattern"], text) is not None


@pytest.mark.parametrize("name", SCHEMAS)
def test_every_field_required_no_nullable_and_patterns_compile(name):
    for node in nodes(SCHEMAS[name]):
        assert isinstance(node["type"], str)
        if node["type"] == "object":
            assert set(node["required"]) == set(node["properties"]) and node["additionalProperties"] is False
        if "pattern" in node:
            re.compile(node["pattern"])


@pytest.mark.parametrize("name", SCHEMAS)
def test_every_reason_is_not_blank(name):
    reasons = [n["properties"]["reason"] for n in nodes(SCHEMAS[name]) if "reason" in n.get("properties", {})]
    assert reasons and all(r["pattern"] == NOT_BLANK for r in reasons)
    assert not matches(reasons[0], " \n") and matches(reasons[0], "x")


NEW, AMEND = ASSIGN["properties"]["newGroup"]["properties"], ASSIGN["properties"]["amend"]["items"]["properties"]
GROUP_FIELDS = {"group": ASSIGN["properties"]["group"], "newGroup.id": NEW["id"], "amend.group": AMEND["group"]}


def test_assign_limits_come_from_the_gate():
    assert NEW["description"]["maxLength"] == AMEND["description"]["maxLength"] == MAX_DESCRIPTION
    assert [SLUG.pattern in GROUP_FIELDS[f]["pattern"] for f in ("group", "newGroup.id")] == [True, True]
    assert AMEND["group"]["pattern"] == SLUG.pattern


# id, an assign group field and a text -> whether its pattern takes the text
@pytest.mark.parametrize("name, text, taken", [
    *(pytest.param(f, text, taken, id=f"{f}-{label}") for f in ("group", "newGroup.id") for text, taken, label in (
        ("", True, "empty-is-no-group"), ("aes-gcm", True, "a-slug"), ('""', False, "quotes"), ("code_0123456789", False, "a-code-made-id"),
        ("Bad Id", False, "not-a-slug"))),
    pytest.param("amend.group", "", False, id="amend.group-empty"),
])
def test_group_pattern(name, text, taken):
    assert matches(GROUP_FIELDS[name], text) is taken


@pytest.mark.parametrize("name", SCHEMAS)
def test_the_api_schema_drops_what_the_messages_api_refuses_and_keeps_the_rest(name):
    schema = SCHEMAS[name]
    before = copy.deepcopy(schema)
    sent = api_schema(schema)
    assert schema == before
    assert not any(k in n for n in nodes(sent) for k in API_UNSUPPORTED)
    assert [n.get("enum") for n in nodes(sent)] == [n.get("enum") for n in nodes(schema)]
    assert [sorted(n.get("properties", {})) for n in nodes(sent)] == [sorted(n.get("properties", {})) for n in nodes(schema)]


@pytest.mark.parametrize("name", SCHEMAS)
def test_a_role_schema_sends_only_allowed_keywords(name):
    for node in nodes(api_schema(SCHEMAS[name])):
        assert set(node) <= API_KEYWORDS, sorted(set(node) - API_KEYWORDS)


def test_a_property_named_like_a_keyword_survives():
    sent = api_schema({"type": "object", "properties": {"pattern": {"type": "string", "pattern": "x"}},
                       "required": ["pattern"], "additionalProperties": False})
    assert sent["properties"] == {"pattern": {"type": "string"}}
