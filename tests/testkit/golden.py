"""A stored document compared parsed, its stamp keys dropped; UPDATE_GOLDEN=1 rewrites the file (refused under CI)."""
import json
import os
from pathlib import Path

import pytest
import yaml

from cryptobench.shared.results.identity import UNSTAMPED

# keys a rerun restamps at a document's top level (each item's, for a list): the run identity's own, and an event's time
STAMPS = (*UNSTAMPED, "ts")
FORMS = {
    ".yaml": (yaml.safe_load, lambda value, width=None: yaml.safe_dump(value, sort_keys=False, width=width)),
    ".yml": (yaml.safe_load, lambda value, width=None: yaml.safe_dump(value, sort_keys=False, width=width)),
    ".json": (json.loads, lambda value: json.dumps(value, indent=1) + "\n"),
    ".jsonl": (lambda text: [json.loads(line) for line in text.splitlines() if line.strip()],
               lambda value: "".join(json.dumps(item) + "\n" for item in value)),
}
# any other golden is raw text: its final newline and line separators compared too
TEXT = (lambda text: text, lambda text: text)


def _without(value, path):
    head, _, rest = path.partition(".")
    if isinstance(value, list):
        return [_without(item, path) for item in value]
    if not isinstance(value, dict):
        return value
    if not rest:
        return {key: item for key, item in value.items() if head not in (key, "*")}
    return {key: _without(item, rest) if key == head or head == "*" else item for key, item in value.items()}


def unstamped(value, drop=()):
    """value without the top-level STAMPS and each dotted key path in drop ("a.b" below a, "*" any key at that place); a list's items
    each lose them."""
    for path in (*STAMPS, *drop):
        value = _without(value, path)
    return value


def _ci() -> bool:
    return os.environ.get("CI", "").lower() in ("true", "1")


def check(path: Path, actual, drop=(), header="", width=None):
    """actual is the document (or its text, parsed by the golden's suffix); a .txt or other golden compares as raw text. drop adds key
    paths to the stamps; a rewrite starts with header and folds a yaml file at width, so a regenerated file keeps its form."""
    parse, dump = FORMS.get(path.suffix, TEXT)
    value = unstamped(parse(actual) if isinstance(actual, str) else actual, drop)
    if os.environ.get("UPDATE_GOLDEN") == "1":
        if _ci():
            pytest.fail(f"{path}: UPDATE_GOLDEN is refused under CI")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((header + (dump(value, width=width) if width else dump(value))).encode())
        pytest.skip(f"golden rewritten: {path}")
    assert path.is_file(), f"{path}: no golden; run with UPDATE_GOLDEN=1 to write it"
    assert value == unstamped(parse(path.read_bytes().decode()), drop), f"{path}: differs (UPDATE_GOLDEN=1 rewrites it)"
