"""perf-repair's catalogue files read through DocumentKind.read: bad YAML or another schema version is a coded input error."""
import pytest

from perfrepair.catalog.sdk_constants import sdk_constants
from perfrepair.catalog.upgrades import Upgrades
from cryptobench.shared.errors.input_error import InputError

READERS = {"sdk-constants": sdk_constants.__wrapped__, "upgrades": Upgrades.load}
TEXTS = {"bad-yaml": ("schemaVersion: 1\nconstants: [\n", ""), "other-schema": ("schemaVersion: 99\n", "^unsupported_schema_version: f.yaml: 99, this build reads 1$")}


@pytest.mark.parametrize("reader, text", [(r, t) for r in READERS for t in TEXTS])
def test_a_damaged_catalogue_file_is_an_input_error(tmp_path, reader, text):
    body, message = TEXTS[text]
    (tmp_path / "f.yaml").write_text(body)
    with pytest.raises(InputError, match=message or None):
        READERS[reader](tmp_path / "f.yaml")
