"""read_yaml, read_json and DocumentKind.read: a missing, unreadable or unparsable file is one coded refusal; missing= is the absent value."""
import os

import pytest

from cryptobench.shared.document.document import DocumentKind, read_json, read_yaml
from cryptobench.shared.errors.input_error import InputError


@pytest.mark.parametrize("read", [read_yaml, read_json, DocumentKind("thing", 1).read])
def test_a_missing_file_is_missing_file(tmp_path, read):
    with pytest.raises(InputError, match=rf"^missing_file: {tmp_path / 'absent'}$") as refused:
        read(tmp_path / "absent")
    assert refused.value.code == "missing_file"


@pytest.mark.parametrize("read", [read_yaml, read_json])
def test_a_directory_is_not_readable(tmp_path, read):
    with pytest.raises(InputError, match=rf"^not_readable: {tmp_path}: "):
        read(tmp_path)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_file_without_read_permission_is_not_readable(tmp_path):
    locked = tmp_path / "locked.json"
    locked.write_text("{}")
    locked.chmod(0)
    try:
        with pytest.raises(InputError, match=rf"^not_readable: {locked}: Permission denied$"):
            read_json(locked)
    finally:
        locked.chmod(0o600)


def test_bad_json_is_invalid_json_at_its_line_and_column(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{\n  "a": 1,\n}\n')
    with pytest.raises(InputError, match=rf"^invalid_json: {bad}: .* at line 2 column 9$"):
        read_json(bad)
    bad.write_text("[1]")
    with pytest.raises(InputError, match=r"^invalid_json: .*: a list, not a mapping$"):
        read_json(bad)
    assert read_json(bad, list) == [1]


def test_bad_yaml_is_unreadable_yaml(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [\n")
    with pytest.raises(InputError, match=r"^unreadable_yaml: "):
        read_yaml(bad)


def test_missing_is_the_value_of_an_absent_file_and_a_present_one_is_still_read(tmp_path):
    assert read_yaml(tmp_path / "a.yaml", missing={}) == {} and read_json(tmp_path / "a.json", missing=None) is None
    (tmp_path / "a.json").write_text('{"k": 1}')
    assert read_json(tmp_path / "a.json", missing=None) == {"k": 1}
