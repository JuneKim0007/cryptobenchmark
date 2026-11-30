"""read_yaml, read_json and DocumentKind.read: a missing, unreadable or unparsable file is one coded refusal; missing= is the absent value."""
import os

import pytest

from cryptobench.shared.document.document import DocumentKind, read_json, read_yaml
from cryptobench.shared.errors.input_error import InputError

READ_KIND = DocumentKind("thing", 1).read


def absent(tmp_path):
    return tmp_path / "absent"


def folder(tmp_path):
    return tmp_path


def locked(tmp_path):
    path = tmp_path / "locked.json"
    path.write_text("{}")
    path.chmod(0)
    return path


def written(text, name):
    def make(tmp_path):
        (tmp_path / name).write_text(text)
        return tmp_path / name
    return make


@pytest.mark.parametrize("read, make, refused", [
    (read_yaml, absent, r"^missing_file: {path}$"),
    (read_json, absent, r"^missing_file: {path}$"),
    (READ_KIND, absent, r"^missing_file: {path}$"),
    (read_yaml, folder, r"^not_readable: {path}: "),
    (read_json, folder, r"^not_readable: {path}: "),
    pytest.param(read_json, locked, r"^not_readable: {path}: Permission denied$", marks=pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")),
    (read_json, written('{\n  "a": 1,\n}\n', "bad.json"), r"^invalid_json: {path}: .* at line 2 column 9$"),
    (read_json, written("[1]", "list.json"), r"^invalid_json: {path}: a list, not a mapping$"),
    (read_yaml, written("a: [\n", "bad.yaml"), r"^unreadable_yaml: "),
], ids=["yaml-missing", "json-missing", "kind-missing", "yaml-directory", "json-directory", "json-unreadable", "json-bad", "json-shape", "yaml-bad"])
def test_a_file_that_cannot_be_read_is_one_coded_refusal(tmp_path, read, make, refused):
    path = make(tmp_path)
    try:
        with pytest.raises(InputError, match=refused.format(path=path)):
            read(path)
    finally:
        if path.exists():
            path.chmod(0o700)


@pytest.mark.parametrize("read, text, missing, value", [
    (read_yaml, None, {}, {}),
    (read_json, None, None, None),
    (read_json, '{"k": 1}', None, {"k": 1}),
    (read_json, "[1]", None, [1]),
], ids=["yaml-absent", "json-absent", "json-present", "json-list-shape"])
def test_missing_is_the_value_of_an_absent_file_and_a_present_one_is_still_read(tmp_path, read, text, missing, value):
    path = tmp_path / "a"
    if text is not None:
        path.write_text(text)
    shape = list if isinstance(value, list) else dict
    assert read(path, shape, missing=missing) == value
