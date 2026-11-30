"""Digests of what a run was given: providers.bundled, and global.yaml with its test set, bundled list, analysis and deviceState left out."""
import copy, hashlib, json
from pathlib import Path

from cryptobench.shared.settings import authored
from cryptobench.shared.settings.authored import DEVICE_STATE, PASS_ORDER, PASSES
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.document.document import read_yaml


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def digests(global_file):
    """Parsed, not raw: a comment or a reordered key reruns nothing; the bundled list is its own input; analysis only
    shows results (charts, units), so changing it reruns no measurement."""
    given = authored.read(global_file)
    shipped = given.bundled
    return {"bundled": digest(shipped), "config": _config(given)}


def config_digest(global_file):
    """digests()["config"] alone, the one digest of what config a run was given; None for an absent file."""
    return _config(authored.read(global_file)) if Path(global_file).is_file() else None


def _config(given):
    document = copy.deepcopy(given.document)
    document.pop("analysis", None)
    # the device's state is judged, never measured: a changed rule reruns nothing
    document.pop(DEVICE_STATE, None)
    (document.get("providers") or {}).pop("bundled", None)
    run = document.get("run")
    # a list, so its order is digested; a pass it leaves out measures nothing; :config refused a bad list before any digest
    if isinstance(run, dict) and PASS_ORDER in run:
        run[PASSES] = {name: entry for name, entry in (run.get(PASSES) or {}).items() if name in (run[PASS_ORDER] or [])}
    path = given.test_set
    if path and not path.is_file():
        raise CommandError(f"missing_file: {path} (selection.testSet)")
    selected = read_yaml(path) if path else None
    return digest({"global": document, "testSet": selected})
