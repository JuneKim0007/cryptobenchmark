"""The guide's device-level steps, once per device: prerequisites (the probe and the used set), targets, grouping, the
pair interop check, the summary."""
from __future__ import annotations

from dataclasses import replace as with_fields
from pathlib import Path

from cryptobench.shared.paths import AppTree, GroupingTree, RunTree
from .. import run_dir as rd
from ..device.coverage import Coverage, coverage
from ..device.interop import check_pairs, unreachable
from ..device.missing_rows import measured_rows
from ..device.stage import probe_device
from ..device.used import clear_used, write_used
from cryptobench.shared.errors.failures import AgentFailed, BenchmarkRunError, GateError
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.event import END
from ..dto.interop import NOT_CHECKABLE
from ..dto.used import SITE
from ..dto.metrics import METRICS, Metric
from ..dto.perf_mode import PerfMode
from cryptobench.shared.digest.tree import file_digest
from ..grouping.__main__ import main as grouping_main
from cryptobench.shared.log.emit import emit, step
from cryptobench.shared.stop.terminate import terminate
from ..report.command import device_summary
from ..review.sheet import write_sheet
from ..run_dir.done_record import RunRecord
from ..screen.catalog import screening_catalog
from ..validation.failed import ValidationFailed
from .app_steps import app
from .gate_steps import GROUPED, USED, gate
from .index import write_index
from .state import Guide, check_exit, halt
from .target_file import write_targets
from cryptobench.shared.log.crypto_log import DEBUG_LINE

INBOUND = "python3 -m perfrepair.data_handler.inbound --device-results <device>"
GROUPING = ("python3 -m perfrepair.grouping build --device-results <device>, then "
            "`grouping assign --device-results <device>` and `grouping report --device-results <device>`")
NAMED = "or leave --device-results and device.id unset so the guide makes the device stage itself"
# what leaves a target to its own app step; any other error ends the guide
UNDETECTED = (Halt, ValidationFailed, ValueError, OSError, GateError, BenchmarkRunError, AgentFailed)


def detect_targets(g: Guide, device: Path) -> list[str]:
    """Each target's app step on the probe, before the benchmark; one that fails stops later at its own app step."""
    g.device, found = device, []
    for root in g.targets:
        one = with_fields(g, app_root=root)
        try:
            detail = app(one) if root.is_dir() else None
        except UNDETECTED as e:
            emit("guide", "detect", END, app=one.app_id, outcome="stop", detail=str(e))
            continue
        if detail is not None:
            g.detected.add(one.app_id)
            found.append(one.app_id)
            emit("guide", "detect", END, app=one.app_id, outcome="ok", detail=detail)
    return found


def _used(g: Guide) -> str:
    if not g.filter_by_apps:
        clear_used(g.device)
        return ""
    if g.root is None and not GroupingTree(g.device).items.is_file():
        return ""
    used = write_used(g.device, detect_targets(g, g.device)) if g.root is None else rd.load_used(g.device)
    return f", used set {len(used.items)} of {used.deviceItems} items for {len(used.apps)} app folders"


def _modes(g: Guide) -> list[PerfMode]:
    return [g.app_modes.get(r, g.mode).perf for r in g.targets] or [g.mode.perf]


def _measured(g: Guide) -> PerfMode:
    """What the one benchmark must measure: every key of every target's own perfMode."""
    modes = _modes(g)
    return modes[0] if len({m.name for m in modes}) == 1 else PerfMode.union(modes)


def _required(g: Guide) -> tuple[Metric, ...]:
    """A union reads as a strict list; only the targets that are strict make a metric required."""
    modes = _modes(g)
    return tuple(m for m in METRICS if any(m in mode.required for mode in modes))


def open_record(g: Guide, folder: Path) -> None:
    """The run's record on the folder, once: its lock taken and --on-existing applied before any stage reads it."""
    g.device = folder
    if g.record is not None:
        return
    # bytes, not run_inputs: a static-only run never needs the config's test set
    config = {"config": file_digest(g.config) if g.config else None,
              "settings": file_digest(g.settings.file) if g.settings and g.settings.file else None}
    try:
        g.record = RunRecord.open(folder, g.run_id, g.on_existing, {**config, "screening": g.catalog.sha256},
                                  g.run_settings)
    except InputError as e:
        if e.code not in ("run_exists", "device_busy"):
            raise
        halt(g, e.code, str(e).split(": ", 1)[1])
    g.missing.open(folder)


def prerequisites(g: Guide) -> str:
    # resolved and checked before any step runs, so a bad catalog stops the guide first
    g.catalog = screening_catalog(g.settings)
    if g.root is not None:
        detect = (lambda folder: detect_targets(g, folder)) if g.filter_by_apps else None
        # named: a stop inside it still finds the folder its log goes to
        made = probe_device(g.root, g.catalog, g.config, g.on_device, echo=g.echo, refresh=g.refresh,
                            detect=detect, perf=_measured(g), required=_required(g), bundled=g.bundled,
                            named=lambda folder: open_record(g, folder), missing=g.missing)
        g.device, g.base_config = made.folder, made.config
        for app_id in sorted(g.detected):
            g.missing.put(f"measured {app_id}", measured_rows(g.device, app_id))
    if not (RunTree(g.device).manifest).is_file():
        halt(g, "missing_results", f"{RunTree(g.device).manifest} absent; --device-results is a folder cryptobenchmark wrote")
    open_record(g, g.device)
    for path in (RunTree(g.device).rows, RunTree(g.device).measurements):
        if not path.is_file():
            halt(g, "missing_device_stage", f"{path} absent; inbound is a device-level stage, made once per device: "
                                            f"{INBOUND}, {NAMED}")
    problems = g.catalog.mismatch(rd.load_screen_catalog(GroupingTree(g.device)))
    if problems:
        halt(g, "screening_catalog_mismatch", problems[0].split(": ", 1)[1])
    said = f"device results {g.device}, catalog {g.catalog.source}" + _used(g)
    gate(g, USED, _measured(g))
    return said


REUSED_GROUPING = "every item decided, saved files current"


def _no_decision(g: Guide, what: str) -> None:
    halt(g, "missing_device_stage", f"{what}; grouping is a device-level stage, made once per device: {GROUPING}, {NAMED}")


def _regroup(g: Guide, seen: Coverage) -> str:
    unused = "" if seen.not_used is None else f", {seen.not_used} not used by the targets"
    if seen.pending:
        said = f"ran: {len(seen.pending)} of {seen.asked} items asked{unused}"
    else:
        said = f"rebuilt from the kept decisions, no item asked{unused}"
    with step("device", "grouping") as s:
        if seen.pending:
            check_exit(g, grouping_main(["assign", "--device-results", str(g.device), *g.grouping_args]), "grouping_failed",
                       "grouping assign")
        check_exit(g, grouping_main(["report", "--device-results", str(g.device), *g.config_args]), "grouping_failed",
                   "grouping report")
        s.outcome, s.detail = "ran", said.removeprefix("ran: ")
        s.count(items=seen.asked, asked=len(seen.pending), **_not_used(seen))
    return said


def _not_used(seen: Coverage) -> dict:
    return {} if seen.not_used is None else {"notUsed": seen.not_used}


def grouping(g: Guide) -> str:
    """The guide's one device-level model step: only what coverage finds missing is asked; then the gate, since grouping
    decides the candidates."""
    said = _grouping(g)
    gate(g, GROUPED, _measured(g))
    return said


def _grouping(g: Guide) -> str:
    paths = GroupingTree(g.device)
    if not paths.items.is_file() and g.root is None:
        _no_decision(g, f"{paths.items} absent")
    seen = coverage(paths)
    if seen.current:
        emit("device", "grouping", END, outcome="reused", detail=REUSED_GROUPING,
             data={"counts": {"items": seen.asked, **_not_used(seen)}})
        return "reused"
    return _regroup(g, seen)


def interop(g: Guide) -> str:
    """The pairs app sites reach, checked before any option is built."""
    used = rd.load_used(g.device) if g.filter_by_apps else None
    sites = frozenset(u.item for u in used.items if u.via == SITE) if used else None
    why = unreachable(g.device, g.on_device)
    done = check_pairs(g.device, sites, why is None)
    said = f"{done.planned} pairs, {done.reused} reused, {done.ran} checked"
    if done.pending:
        terminate("interop_unverified", f"{done.pending} of {done.planned} pairs have no verdict for this setup: {why}",
                  stage="guide", step="interop")
        return said + f", {done.pending} not run"
    for r in done.results:
        if r.result == NOT_CHECKABLE:
            terminate("interop_unverified", f"{r.a} and {r.b}: {NOT_CHECKABLE}: {r.reason}", stage="guide", step="interop", item=r.group)
    counts = {k: sum(r.result == k for r in done.results) for k in sorted({r.result for r in done.results})}
    return said + "".join(f", {n} {k}" for k, n in counts.items())


def summary(g: Guide) -> str:
    # the accuracy sheet covers every decision this run made, also when no app reached its report
    write_sheet(g.device)
    write_index(g.device)
    if not any((AppTree.at(d).report).is_file() for d in RunTree(g.device).apps()):
        return "no app has a report yet"
    doc = device_summary(g.device, echo=DEBUG_LINE)
    return f"{RunTree(g.device).summary}: {len(doc['apps'])} apps, {doc['funnel']['interopPassed']} scopes interop passed"


DEVICE_LEVEL = (("prerequisites", prerequisites), ("targets", write_targets), ("grouping", grouping), ("interop", interop))
# target detect, used set, benchmark, inbound: prerequisites alone calls no model
DEVICE_STAGE = DEVICE_LEVEL[:1]
