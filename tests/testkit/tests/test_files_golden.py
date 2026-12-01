import json

import pytest
import yaml

from testkit.files import tree, yaml_file
from testkit.golden import check


def test_tree_writes_each_document_by_its_suffix(tmp_path):
    tree(tmp_path, {"a.yaml": {"k": 1}, "d": {"b.json": [1], "c.txt": "plain"}})
    assert yaml.safe_load((tmp_path / "a.yaml").read_text()) == {"k": 1} and json.loads((tmp_path / "d/b.json").read_text()) == [1]
    assert (tmp_path / "d/c.txt").read_text() == "plain" and yaml_file(tmp_path / "x/y.yml", "t: 1\n").read_text() == "t: 1\n"


def outcome(path, actual, **options):
    """What check() did, named, so a rewrite rule that regresses turns a row red instead of skipping it."""
    try:
        check(path, actual, **options)
    except AssertionError as error:
        return "differs" if "differs" in str(error) else "missing"
    except pytest.skip.Exception as skipped:
        return "rewritten" if "golden rewritten" in str(skipped) else "skipped"
    except pytest.fail.Exception as failed:
        return "refused" if "refused under CI" in str(failed) else "failed"
    return "equal"


# row -> (golden name, stored text, actual, drop or None, expected outcome)
COMPARED = {
    "top-stamp-dropped": ("g.yaml", "a: 1\n", {"a": 1, "runId": "r2"}, None, "equal"),
    "each-item-ts-dropped": ("g.jsonl", '{"ts": "t1", "n": 1}\n', '{"ts": "t2", "n": 1}\n', None, "equal"),
    "nested-stamp-kept": ("g.yaml", "a: 1\ngeneratedFrom: {layers: [x]}\nrun: {generatedFrom: {layers: [x]}}\n",
                          {"a": 1, "run": {"generatedFrom": {"layers": ["y"]}}}, None, "differs"),
    "drop-adds-to-the-stamps": ("g.yaml", "a: 1\nrun: {at: 1}\n", {"a": 1, "runId": "r", "run": {"at": 2}}, ("run.at",), "equal"),
    "star-at-the-end": ("g.yaml", "a: {x: 1}\n", {"a": {"y": 2}}, ("a.*",), "equal"),
    "star-in-the-middle": ("g.yaml", "a: {p: {at: 1}, q: {at: 2, k: 1}}\n", {"a": {"p": {"at": 3}, "q": {"at": 4, "k": 1}}}, ("a.*.at",), "equal"),
    "value-differs": ("g.yaml", "a: 1\n", {"a": 2}, None, "differs"),
    "text-equal": ("g.txt", "one\ntwo\n", "one\ntwo\n", None, "equal"),
    "text-final-newline-differs": ("g.txt", "one\ntwo\n", "one\ntwo", None, "differs"),
    "text-separator-differs": ("g.txt", "one\r\ntwo\n", "one\ntwo\n", None, "differs"),
}


@pytest.mark.parametrize("update", [None, "0", "true", "yes"], ids=["no-update", "update-0", "update-true", "update-yes"])
@pytest.mark.parametrize("row", COMPARED, ids=list(COMPARED))
def test_a_golden_is_compared_parsed_without_stamps_unless_update_is_1(tmp_path, monkeypatch, row, update):
    name, stored, actual, drop, expected = COMPARED[row]
    monkeypatch.delenv("UPDATE_GOLDEN", raising=False)
    if update:
        monkeypatch.setenv("UPDATE_GOLDEN", update)
    (tmp_path / name).write_bytes(stored.encode())
    assert outcome(tmp_path / name, actual, **({"drop": drop} if drop else {})) == expected
    assert (tmp_path / name).read_bytes().decode() == stored


@pytest.mark.parametrize("ci, expected", [(None, "rewritten"), ("true", "refused"), ("1", "refused"), ("false", "rewritten"), ("0", "rewritten")],
                         ids=["no-ci", "ci-true", "ci-1", "ci-false", "ci-0"])
def test_update_golden_1_rewrites_without_stamps_unless_ci(tmp_path, monkeypatch, ci, expected):
    monkeypatch.delenv("CI", raising=False)
    if ci:
        monkeypatch.setenv("CI", ci)
    monkeypatch.setenv("UPDATE_GOLDEN", "1")
    (tmp_path / "g.yaml").write_text("a: 0\n")
    assert outcome(tmp_path / "g.yaml", {"a": 1, "runId": "r1"}) == expected
    assert yaml.safe_load((tmp_path / "g.yaml").read_text()) == ({"a": 1} if expected == "rewritten" else {"a": 0})


def test_a_rewrite_keeps_its_header_and_width(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("UPDATE_GOLDEN", "1")
    long = {"a": " ".join(["word"] * 40)}
    assert outcome(tmp_path / "g.yaml", long, header="# made by a test\n", width=400) == "rewritten"
    assert (tmp_path / "g.yaml").read_text() == "# made by a test\n" + yaml.safe_dump(long, sort_keys=False, width=400)
