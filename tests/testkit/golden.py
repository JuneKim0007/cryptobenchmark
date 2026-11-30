"""A stored document compared parsed, its stamp keys dropped at every depth; UPDATE_GOLDEN=1 rewrites the file instead."""
import json
import os
from pathlib import Path

import yaml

from cryptobench.shared.results.identity import UNSTAMPED

# keys a rerun restamps: the run identity's own, and an event's time
STAMPS = (*UNSTAMPED, "ts")
FORMS = {
    ".yaml": (yaml.safe_load, lambda value: yaml.safe_dump(value, sort_keys=False)),
    ".yml": (yaml.safe_load, lambda value: yaml.safe_dump(value, sort_keys=False)),
    ".json": (json.loads, lambda value: json.dumps(value, indent=1) + "\n"),
    ".jsonl": (lambda text: [json.loads(line) for line in text.splitlines() if line.strip()],
               lambda value: "".join(json.dumps(item) + "\n" for item in value)),
}
TEXT = (str.splitlines, lambda lines: "".join(line + "\n" for line in lines))


def unstamped(value, drop=STAMPS):
    if isinstance(value, dict):
        return {key: unstamped(item, drop) for key, item in value.items() if key not in drop}
    if isinstance(value, list):
        return [unstamped(item, drop) for item in value]
    return value


def check(path: Path, actual, drop=STAMPS):
    """actual is the document (or its text, parsed by the golden's suffix); a .txt or other golden compares line by line."""
    parse, dump = FORMS.get(path.suffix, TEXT)
    value = parse(actual) if isinstance(actual, str) else actual
    if os.environ.get("UPDATE_GOLDEN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dump(value))
        return
    assert path.is_file(), f"{path}: no golden; run with UPDATE_GOLDEN=1 to write it"
    assert unstamped(value, drop) == unstamped(parse(path.read_text()), drop), f"{path}: differs (UPDATE_GOLDEN=1 rewrites it)"
