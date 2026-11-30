import re

import pytest

from cryptobench.shared import paths
from facade.index import SettingsIndexError, read_index

GOOD = "schemaVersion: 1\nresults: r\ncrypto: {config: c/global.yaml}\nllm: {config: l/p.yaml}\n"


def fields(found):
    return (found.results, found.crypto_config, found.llm_config, found.harness_config, found.run_id, found.on_existing)


def read(tmp_path, text):
    """The index read from text (None: the committed example; ... : no file at all), or its refusal's message."""
    if text is None:
        return read_index(paths.repo().facade_example)
    if text is not ...:
        (tmp_path / "s.yaml").write_text(text)
    try:
        return read_index(tmp_path / "s.yaml")
    except SettingsIndexError as e:
        return SettingsIndexError(str(e))


def repository():
    r = paths.repo()
    return (r.default_results, r.default_global, r.perfrepair_settings, None, None, "overwrite")


# id, the index text, the fields read (a callable of the folder), or the refusal's leading code as a pattern
ROWS = [
    ("paths-resolve-against-the-holding-file", GOOD + "run: {id: one, onExisting: resume}\n",
     lambda t: (t / "r", t / "c/global.yaml", t / "l/p.yaml", None, "one", "resume")),
    ("an-empty-run-takes-a-new-id-and-overwrites", GOOD + "run: {id: , onExisting: }\n",
     lambda t: (t / "r", t / "c/global.yaml", t / "l/p.yaml", None, None, "overwrite")),
    ("the-example-names-the-repository-defaults", None, lambda _t: repository()),
    *((f"bad-key-{extra.strip()}", GOOD + extra, "^" + re.escape(code)) for extra, code in [
        ("typo: 1\n", "unknown_key: ['typo']"),
        ("crypto2: {}\n", "unknown_key: ['crypto2']"),
        ("run: {seed: 1}\n", "unknown_key: run.['seed']"),
        ("run: {onExisting: never}\n", "invalid: run.onExisting never"),
        ("run: {id: 'a/b'}\n", "invalid: run.id a/b"),
        ("run: 3\n", "invalid: run in")]),
    ("bad-file-other-schema", "schemaVersion: 2\nresults: r\ncrypto: {config: c}\nllm: {config: l}\n", "^unsupported_schema_version"),
    ("bad-file-no-results", "schemaVersion: 1\ncrypto: {config: c}\nllm: {config: l}\n", "^missing_key: results"),
    ("bad-file-no-crypto", "schemaVersion: 1\nresults: r\nllm: {config: l}\n", "^missing_key: crypto.config"),
    ("bad-file-no-llm", "schemaVersion: 1\nresults: r\ncrypto: {config: c}\n", "^missing_key: llm.config"),
    ("bad-file-not-a-mapping", "[1]\n", "^unreadable_yaml: .* not a mapping"),
    ("bad-file-broken-yaml", "a: [\n", "^unreadable_yaml"),
    ("no-file-is-missing-file", ..., "^missing_file"),
]


@pytest.mark.parametrize("text, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_index(tmp_path, text, value):
    found = read(tmp_path, text)
    if isinstance(value, str):
        assert isinstance(found, SettingsIndexError) and re.match(value, str(found)), found
    else:
        assert fields(found) == value(tmp_path)
