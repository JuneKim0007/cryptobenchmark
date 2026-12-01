"""measured_check: each used item's planned cases against rows and measurements, one status per (item, operation,
variant, key size, input size, metric): measured, or a gap of one class with its reason (dto/benchmark_coverage.py)."""
from __future__ import annotations

from pathlib import Path

from cryptobench.shared.paths import RunTree
from cryptobench.shared.settings import energy_capture
from .. import run_dir as rd
from cryptobench.shared.results.manifest import read_manifest
from cryptobench.shared.results.manifest import manifest_file
from ..dto.benchmark_coverage import (
    ANY,
    LOST,
    LOW_QUALITY,
    METRIC_MISSING,
    NEVER_PLANNED,
    NO_OPERATION,
    PARTIAL,
    REFUSED,
    REPEATS,
    VARIANT_MISSING,
    Coverage,
    Gap,
)
from cryptobench.shared.catalogue.item_id import parse_qualified, qualified
from ..dto import run_log
from ..dto.metrics import METRICS
from ..dto.perf_mode import PerfMode
from ..dto.used import UsedItem, UsedSet
from cryptobench.shared.document.document import read_yaml
from ..result.estimate import MIN_RUNS

NO_HARNESS_OPERATION = "no_harness_operation: the harness times no operation of this engine type"
NOT_IN_PLAN = "not_in_plan: the selection never planned it"
REFUSING = (run_log.SKIPPED, run_log.NOT_RUNNABLE)
ENERGY_CAPTURES = ("measured",)
PLANNED = "planned"
# what differs between the variants of one planned case
SIBLING_FIELDS = ("id", "variant", "perCall")


def planned_set(device: Path) -> UsedSet:
    """device.filterByApps off: no app narrows the benchmark, so its own plan is what must be measured; no app, no anchor."""
    planned = sorted(_Run(Path(device)).planned)
    return UsedSet(len(planned), {}, tuple(UsedItem(item, PLANNED, ()) for item in planned))


def _metrics(case: dict, perf: PerfMode) -> list[str]:
    """What the case was planned to measure, of what the perfMode selects."""
    planned = set(case.get("metrics") or ("TIME",))
    capture = energy_capture.capture(case, default=None)
    chosen = [m.name for m in METRICS if m.run in planned or (m.kinds and capture in ENERGY_CAPTURES)]
    return [m for m in chosen if m in perf.names]


class _Run:
    """The device folder's plan, rows, summaries and run log, read once."""

    def __init__(self, device: Path):
        manifest, base = read_manifest(RunTree(device).manifest)
        self.manifest = manifest
        prepared = manifest_file(manifest, base, "prepared")
        cases = (read_yaml(prepared).get("cases") or []) if prepared else []
        self.rows = {r.rowId: r for r in rd.load_rows(device)}
        self.summaries = rd.load_measurements(device).byRow
        log = rd.load_run_log(device).entries
        self.refused_case = {i: e.reason or e.status for e in log if e.status == run_log.SKIPPED for i in e.rowIds}
        self.lost_case = {i: e.reason or e.status for e in log if e.status == run_log.UNMEASURED for i in e.rowIds}
        self.refused_item = {qualified(e.type, e.algorithm, e.provider): e.reason or e.status for e in log
                             if e.status in REFUSING and e.type and e.algorithm and e.provider}
        # a case a delta already measured again: the run that lost it twice ended, and no later run spends another delta
        self.retried = set(manifest.retried)
        self.planned: dict[str, list[dict]] = {}
        for c in cases:
            self.planned.setdefault(qualified(c["type"], c["algorithm"], c["provider"]), []).append(c)


def _sibling_measured(run: _Run, item: str, case: dict) -> bool:
    """Another variant of the same planned case has rows: only this variant is missing."""
    def same(c):
        return {k: v for k, v in c.items() if k not in SIBLING_FIELDS}
    return bool(case.get("variant")) and any(c["id"] in run.rows for c in run.planned.get(item, ())
                                             if c.get("variant") != case["variant"] and same(c) == same(case))


def _case_gaps(run: _Run, item: str, case: dict, metrics: list[str]) -> tuple[int, list[Gap]]:
    cid = case["id"]
    row = run.rows.get(cid)
    shape = (item, row.operation if row else case.get("operation") or ANY, case.get("variant") or ANY,
             row.keySize if row else case.get("keySize"), row.inputSize if row else case.get("inputSize"))
    measured, gaps = 0, []
    for metric in metrics:
        summary = (run.summaries.get(cid) or {}).get(metric)
        if summary and summary.n >= MIN_RUNS:
            measured += 1
            continue
        if summary:
            cls, why = LOW_QUALITY, f"too_few_runs: {summary.n} runs, the estimate needs {MIN_RUNS}"
        elif row:
            cls, why = PARTIAL, f"{METRIC_MISSING}: the case has no {metric} runs"
        elif cid in run.refused_case:
            cls, why = REFUSED, run.refused_case[cid]
        elif cid not in run.retried and _sibling_measured(run, item, case):
            cls, why = PARTIAL, f"{VARIANT_MISSING}: another variant of the case was measured, not {case['variant']}"
        else:
            why = run.lost_case.get(cid) or "no_samples: planned, absent from benchmark.json"
            cls = REPEATS if cid in run.retried else LOST
        gaps.append(Gap(*shape, metric, cls, why, cid))
    return measured, gaps


def measured_check(device: Path, used: frozenset[str], perf: PerfMode) -> Coverage:
    device = Path(device)
    run = _Run(device)
    measured, gaps = 0, []
    for item in sorted(used):
        if run.manifest.operations_of(parse_qualified(item)[0]) == ():
            gaps.append(Gap(item, ANY, ANY, None, None, ANY, NO_OPERATION, NO_HARNESS_OPERATION))
            continue
        cases = run.planned.get(item)
        if not cases:
            refused = run.refused_item.get(item)
            gaps.append(Gap(item, ANY, ANY, None, None, ANY, REFUSED if refused else NEVER_PLANNED, refused or NOT_IN_PLAN))
            continue
        for case in cases:
            n, found = _case_gaps(run, item, case, _metrics(case, perf))
            measured, gaps = measured + n, gaps + found
    return Coverage(tuple(sorted(used)), measured, tuple(gaps))
