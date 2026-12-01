"""devices.yaml: aliases name device keys; no file is no aliases; a bad file is refused with its code."""
import pytest

from cryptobench.shared.device import aliases
from cryptobench.shared.errors.input_error import InputError


@pytest.mark.parametrize("text, read", [
    (None, {}),
    ("schemaVersion: 1\naliases: {pixel10: 56301AAAA00001, api33: 'emulator:cb-api33'}\n", {"pixel10": "56301AAAA00001", "api33": "emulator:cb-api33"}),
    ("schemaVersion: 1\naliases: [a]\n", "invalid_alias"),
    ("schemaVersion: 1\naliases: {'a:b': X}\n", "invalid_alias"),
    ("schemaVersion: 1\naliases: {a: ''}\n", "invalid_alias"),
    ("schemaVersion: 1\naliases: {a: X, b: X}\n", "duplicate_alias"),
    ("schemaVersion: 1\nalias: {a: X}\n", "unknown_keys"),
    ("schemaVersion: 1\naliases: {a: [\n", "unreadable_yaml"),
    ("schemaVersion: 2\naliases: {}\n", "unsupported_schema_version: devices.yaml: 2, this build reads 1"),
], ids=["no-file", "aliases-name-keys", "not-a-mapping", "colon-in-name", "empty-key", "duplicate", "unknown-key", "unreadable", "other-schema"])
def test_read(text, read, tmp_path):
    path = tmp_path / "devices.yaml"
    if text is not None:
        path.write_text(text)
    if isinstance(read, str):
        with pytest.raises(InputError) as refused:
            aliases.read(path)
        assert refused.value.code == read if ":" not in read else str(refused.value).startswith(read)
    else:
        assert aliases.read(path) == read
