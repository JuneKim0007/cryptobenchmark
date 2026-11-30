import json

import pytest
import yaml

from testkit.files import tree, yaml_file
from testkit.golden import check


def test_tree_writes_each_document_by_its_suffix(tmp_path):
    tree(tmp_path, {"a.yaml": {"k": 1}, "d": {"b.json": [1], "c.txt": "plain"}})
    assert yaml.safe_load((tmp_path / "a.yaml").read_text()) == {"k": 1} and json.loads((tmp_path / "d/b.json").read_text()) == [1]
    assert (tmp_path / "d/c.txt").read_text() == "plain" and yaml_file(tmp_path / "x/y.yml", "t: 1\n").read_text() == "t: 1\n"


@pytest.mark.parametrize("name, stored, actual, equal", [
    ("g.yaml", "a: 1\n", {"a": 1, "runId": "r2"}, True),
    ("g.jsonl", '{"ts": "t1", "n": 1}\n', '{"ts": "t2", "n": 1}\n', True),
    ("g.yaml", "a: 1\ngeneratedFrom: {layers: [x]}\nrun: {generatedFrom: {layers: [x]}}\n", {"a": 1, "run": {"generatedFrom": {"layers": ["y"]}}}, False),
    ("g.yaml", "a: 1\n", {"a": 2}, False),
    ("g.txt", "one\ntwo\n", "one\ntwo", True),
], ids=["top-stamp-dropped", "each-item-ts-dropped", "nested-stamp-kept", "value-differs", "text-lines"])
@pytest.mark.parametrize("update", [None, "0"], ids=["no-update", "update-0-compares"])
def test_a_golden_is_compared_parsed_without_stamps(tmp_path, monkeypatch, name, stored, actual, equal, update):
    monkeypatch.delenv("UPDATE_GOLDEN", raising=False)
    if update:
        monkeypatch.setenv("UPDATE_GOLDEN", update)
    (tmp_path / name).write_text(stored)
    if equal:
        check(tmp_path / name, actual)
    else:
        with pytest.raises(AssertionError, match="differs"):
            check(tmp_path / name, actual)


def test_update_golden_rewrites_it_without_stamps_and_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("UPDATE_GOLDEN", "1")
    with pytest.raises(pytest.skip.Exception, match="golden rewritten"):
        check(tmp_path / "new.yaml", {"a": 1, "runId": "r1"})
    assert yaml.safe_load((tmp_path / "new.yaml").read_text()) == {"a": 1}
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception, match="refused under CI"):
        check(tmp_path / "new.yaml", {"a": 2})
    assert yaml.safe_load((tmp_path / "new.yaml").read_text()) == {"a": 1}
