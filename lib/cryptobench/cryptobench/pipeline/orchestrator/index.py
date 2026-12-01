"""index.yaml: one listing across a session's runs, read from the files each run wrote: per case its suite (the tier), device, target,
whether configured, prepared or skipped (with the code), how many runs measured it, and its from:; records read this, never regenerate ids."""
from __future__ import annotations


from pathlib import Path

from cryptobench.pipeline.orchestrator.summary import Row
from cryptobench.shared import paths
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.document.dump import FLOW_LEAVES, dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.results import skipped
from cryptobench.shared.document.document import read_json
from cryptobench.shared.settings import providers_tree
from cryptobench.shared.document.optional import optional

SCHEMA_VERSION = 1
TIME = "timeNs"


def runs_measured(benchmark: Path) -> dict[str, int]:
    """Case id -> the timed runs benchmark.json holds for it; the first metric when it has no time."""
    measured = {}
    for case in optional(benchmark, lambda path: read_json(path).get("cases", []), []):
        metrics = case.get("metrics") or {}
        metric = metrics.get(TIME) or next(iter(metrics.values()), {})
        measured[case["id"]] = len(metric.get("runs") or [])
    return measured


def entry_origin(effective: dict, provider: str, kind: str, name: str):
    entry = providers_tree.keys(effective, provider, kind).get(name)
    return entry.get("from") if isinstance(entry, dict) else None


def run_cases(row: Row, unit: Path) -> list[dict]:
    tree = paths.RunTree(unit)
    base = {"suite": row.suite, "device": unit.parent.name, "target": row.target}
    effective = read_yaml(tree.configuration.effective, missing={})
    prepared = read_yaml(tree.preparation.prepared, missing={}).get("cases", [])
    skips = skipped.records(read_yaml(tree.preparation.skipped, missing={}))
    measured = runs_measured(tree.benchmark.json)
    cases = [{"id": c["id"], **base, "configured": True, "prepared": True, "skip": None, "runs": measured.get(c["id"], 0), "from": c.get("from")}
             for c in prepared]
    for skip in skips:
        cases.append({"id": skip.get("caseId"), **base, "configured": True, "prepared": False, "skip": skip.get("code"), "runs": 0,
                      "from": entry_origin(effective, skip.get("provider"), skip.get("type"), skip.get("name"))})
    report = read_yaml(tree.configuration.report, missing={})
    for skip in skipped.records(report, skipped.REPORT_DOC):
        entry = ".".join(str(skip.get(k, "*")) for k in ("provider", "type", "name"))
        cases.append({"id": None, "entry": entry, **base, "configured": False, "prepared": False, "skip": skip.get("code"),
                      "runs": 0, "from": None})
    return cases


def written(name: str, rows: list[Row], path: Path) -> Path:
    runs = [{"target": r.target, "suite": r.suite, "state": r.state, "code": r.code, "results": r.results} for r in rows]
    cases = [case for r in rows if r.results for case in run_cases(r, Path(r.results))]
    return write_text(path, dump_yaml({"schemaVersion": SCHEMA_VERSION, "session": name, "runs": runs, "cases": cases}, FLOW_LEAVES))
