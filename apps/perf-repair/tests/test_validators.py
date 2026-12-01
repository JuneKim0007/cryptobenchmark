"""The validators against a hand edit: each stored document, mutated, reports exactly its named problems; the untouched folder none."""
import json
import re

import pytest

from cryptobench.shared.paths import GroupingTree
from perfrepair.check.run import validate_run
from perfrepair.screen.catalog import screening_catalog
from perfrepair.validation.__main__ import main as validation_main


def outbox(folder):
    return GroupingTree(folder).root / "outbox"


def active(folder):
    return (outbox(folder) / "active").read_text().strip()


def charter(folder):
    return outbox(folder) / active(folder) / "charter.json"


def edit_json(path, change):
    doc = json.loads(path.read_text())
    change(doc)
    path.write_text(json.dumps(doc))


def older_outbox(folder):
    older = outbox(folder) / "0123456789ab"
    older.mkdir()
    (older / "000001.json").write_bytes((outbox(folder) / active(folder) / "000001.json").read_bytes())
    (outbox(folder) / "active").write_text("0123456789ab\n")


def bad_events(folder):
    events = folder / "log" / "events.jsonl"
    good = json.loads(events.read_text().splitlines()[0])
    with events.open("a") as f:
        f.write(json.dumps({**good, "kind": "guess", "durationMs": "3"}) + "\nnot json\n{\"schemaVersion\": 1")


def run_problems(folder):
    return {k: v for k, v in validate_run(folder, screening_catalog(None)).items() if v}


KNOWLEDGE = ["knowledge differs from the replay of the outbox", "knowledge.json differs from the rebuild of the outbox, byte for byte"]
REBUILT = [*KNOWLEDGE, "cursor.json differs from the rebuild of the outbox, byte for byte"]
CHARTER = "grouping/outbox/{active}/charter.json"

# id, fixtures (the folder's first), the hand edit, the validator, its problems: file -> each problem's pattern ({run}, {active} filled)
ROWS = [
    ("the-recorded-run-has-none", ("run",), lambda f: None, run_problems, {}),
    ("an-item-in-two-groups", ("run",), lambda f: edit_json(GroupingTree(f).groups, lambda d: d["groups"][0]["members"].append(
        d["groups"][1]["members"][0])), run_problems, {"grouping/groups.json": [
            "item 3: in 2 groups", "item 3: the catalog places it elsewhere, but in group cipher-s-aes-gcm-nopadding; rerun assign",
            "item 3: indexed under 'digest-n-sha-256', member of 'cipher-s-aes-gcm-nopadding'"]}),
    ("a-dropped-item-the-outbox-never-dropped", ("run",), lambda f: edit_json(GroupingTree(f).knowledge, lambda d: d["dropped"].append(999)),
     run_problems, {"grouping": KNOWLEDGE}),
    ("an-active-switched-to-an-older-outbox", ("asked_by_model", "run"), older_outbox, run_problems, {
        "grouping/outbox/0123456789ab/charter.json": ["charter_missing: {run}/grouping/outbox/0123456789ab/charter.json"],
        "grouping": ["knowledge version 4 is not the 1 records committed", *REBUILT]}),
    ("an-active-outside-the-outbox-is-reported-not-raised", ("run",),
     lambda f: (outbox(f) / "active").write_text("../elsewhere\n"), run_problems,
     {"grouping": ["outbox_active_invalid: {run}/grouping/outbox/active holds '../elsewhere'"]}),
    ("a-charter-edited-hashes-to-another-folder", ("run",), lambda f: edit_json(charter(f), lambda d: d["system"].update(text="edited")),
     run_problems, {CHARTER: [r"charter_mismatch: {run}/grouping/outbox/{active}/charter.json hashes to [0-9a-f]{{12}}, not {active}"]}),
    ("a-charter-missing", ("run",), lambda f: charter(f).unlink(), run_problems,
     {CHARTER: ["charter_missing: {run}/grouping/outbox/{active}/charter.json"]}),
    ("events-jsonl-a-bad-field-a-bad-line-a-partial-line", ("run",), bad_events, run_problems, {"log/events.jsonl": [
        "line 5: durationMs is str", "line 5: kind 'guess' is not one of \\['static', 'model'\\]",
        "line 6: does not parse: Expecting value: line 1 column 1 \\(char 0\\)", "line 7: partial, its writer stopped mid-line"]}),
    ("a-screen-json-missing-a-verdict", ("run",), lambda f: edit_json(GroupingTree(f).screen, lambda d: d["verdicts"].pop("1")),
     run_problems, {"grouping/screen.json": ["1: no verdict"], "grouping": ["1: no verdict"], "grouping/groups.json": ["1: no verdict"]}),
    ("a-folder-without-rows", ("tmp_path",), lambda f: None, run_problems, {"rows.json": ["missing: {run}/rows.json"]}),
]


@pytest.mark.parametrize("fixtures, mutate, validator, problems", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_validator(request, fixtures, mutate, validator, problems):
    folder = [request.getfixturevalue(name) for name in fixtures][-1]
    mutate(folder)
    names = {"run": str(folder), "active": active(folder) if (outbox(folder) / "active").is_file() else ""}
    escaped = {k: re.escape(v) for k, v in names.items()}
    found = validator(folder)
    assert sorted(found) == sorted(key.format(**names) for key in problems), found
    for key, patterns in problems.items():
        got = found[key.format(**names)]
        assert len(got) == len(patterns) and all(re.fullmatch(p.format(**escaped), line) for p, line in zip(patterns, got)), got


def test_the_recorded_run_groups_one_shared_pair(run):
    assert [g["members"] for g in json.loads(GroupingTree(run).groups.read_text())["groups"] if len(g["members"]) > 1] == [[1, 2]]


def test_the_validation_command_exits_1_on_a_folder_without_rows(tmp_path):
    assert validation_main(["--device-results", str(tmp_path)]) == 1
