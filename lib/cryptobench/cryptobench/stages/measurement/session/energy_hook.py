"""Session hook: the energy source's window around a process, its traces, dry pass and joules; a run measured again in its folder adds a
rails session and keeps the energy of the cases it did not launch again."""
import contextlib, dataclasses, pathlib, statistics, tempfile

from cryptobench.stages.measurement import case_files
from cryptobench.stages.measurement.energy import steps as energy_stage
from cryptobench.stages.measurement.session.measure import Hooks
from cryptobench.shared import paths
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.document.write import write_text
from cryptobench.shared.errors.failures import EnergyError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.results import skipped
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.crypto_log import process_log


# MetricSamples.MIXED_BASELINE: a kept entry's idleBaseline label differs from this run's; the labels are compared, not the idle readings
MIXED_BASELINE = "mixed"


@dataclasses.dataclass
class Folder:
    """One process folder in this run: the energy.json an earlier run left it (a kept run measured again), the rails sessions this run
    recorded in it, the cases this run launched in it, the cases whose earlier energy.json entry it kept (kept_of)."""
    inherited: dict | None = None
    rails: list = dataclasses.field(default_factory=list)
    launched: set = dataclasses.field(default_factory=set)
    kept: frozenset = frozenset()


class EnergyCapture(Hooks):
    """The window spans the device run; a failed energy step costs that process its energy, never its timing."""

    def __init__(self, source, session, captures, discovery, preparation, dry_pass, timed, min_window=None):
        self.source, self.session, self.captures, self.min_window = source, session, captures, min_window
        self.discovery, self.preparation = discovery, preparation
        self.dry_pass, self.timed, self.stack, self.energy_on = dry_pass, timed, None, False
        self.folders = {}

    def before_process(self, process):
        at = paths.Measurement(process.into)
        if not process.redo:
            for stale in (at.energy, *at.rails_traces(), *at.traces.glob("*.perfetto-trace")):
                stale.unlink(missing_ok=True)
            self.folders[process.into] = Folder()
        elif process.into not in self.folders:
            self.folders[process.into] = Folder(inherited(at.energy))
        for case in process.redo:
            energy_stage.guarded(lambda case=case: [trace.unlink(missing_ok=True) for trace in case_traces(at, case)])
        self.stack, self.energy_on = contextlib.ExitStack(), False
        step = lambda: self.open(process.into)
        energy_stage.guarded(step) if self.timed else step()

    def open(self, into):
        # a measured window that does not start still pulls each case's trace: each case is then not_measured
        self.energy_on = "measured" in self.captures
        rails = paths.Measurement(into).next_rails_trace()
        self.stack.enter_context(self.source.window(self.session, into, self.captures, rails))
        self.folders[into].rails.append(rails)
        self.energy_on = True

    def before_case(self, _process, _case):
        if self.energy_on and "measured" in self.captures and self.timed:
            energy_stage.guarded(self.session.cleared)

    def abandon(self, _process):
        try:
            self.stack.close()
        except Exception as error:  # the process's own error goes on; a session left running is the next one's clear
            process_log.coded(f"energy_failed: {one_line(error)}")

    def after_case(self, process, case, _failure):
        """A case's own process may remove the earlier cases' traces on the device, so each case's trace is pulled at once."""
        self.folders[process.into].launched.add(case)
        if self.energy_on and "measured" in self.captures and self.timed:
            expected = process.cases.index(case) + 1
            pulled = []
            energy_stage.guarded(lambda: pulled.append(self.session.pull_traces(paths.Measurement(process.into).traces, fresh=False)))
            count = pulled[0] if pulled else 0
            process_log.progress("traces", f"{case}: {count} pulled" + ("" if count >= expected else f", {expected} expected"))

    def after_process(self, process):
        if not self.energy_on:
            return
        step = lambda: self.closed(process)
        energy_stage.guarded(step) if self.timed else step()
        self.joules(process)

    def closed(self, process):
        """Timed, each step inside is guarded, so only the window's own close can fail here."""
        with self.stack:
            if "measured" in self.captures and self.timed:
                energy_stage.guarded(lambda: process_log.progress("traces", f"{self.session.pull_traces(paths.Measurement(process.into).traces, fresh=False)} pulled"))
            if "dry" in self.captures:
                self.dry_pass(process.into, guarded=self.timed)

    def joules(self, process):
        energy_stage.guarded(lambda: self.written(process, paths.Measurement(process.into).energy))
        energy_stage.guarded(lambda: summarized(process.repetition, paths.Measurement(process.into).energy))

    def written(self, process, out):
        """energy.json into out from the cases this run launched in the folder over its rails sessions, each case's window cut from the session
        that covers it; an earlier run's entries kept for the others; run again, unguarded, after the end idle reading."""
        at, folder = paths.Measurement(process.into), self.folders[process.into]
        cases = [case for case in process.cases if case in folder.launched and at.case(case).is_file()]
        with tempfile.TemporaryDirectory() as scratch:
            data = pathlib.Path(scratch) / paths.BENCHMARK_DATA
            case_files.merge(process.into, cases, data) if cases else write_text(data, json_text({"benchmarks": []}))
            self.source.joules(self.captures, paths.Discovery(self.discovery).energy, self.preparation, data, at.traces, at.energy_dry,
                               self.min_window, out, rails=[path for path in folder.rails if path.is_file()])
        folder.kept = frozenset(kept_of(folder.inherited or {}, folder.launched))
        if folder.kept:
            write_text(out, json_text(merged(folder.inherited, read_json(out), folder.launched)))

    def kept(self, into):
        """The cases of into's energy.json an earlier run's entry stands for, whose lines its record keeps (blocks.refreshed)."""
        return self.folders[into].kept


def inherited(energy):
    """A kept run's energy.json; one that cannot be read leaves its cases without energy, which the next check names (energy_failed)."""
    try:
        return read_json(energy, missing=None)
    except InputError:
        return None


def case_traces(at, case):
    """The Jetpack traces a kept case file names, removed before the case is launched again so the new ones are pulled; an unreadable file
    is an EnergyError, the guarded energy failure."""
    try:
        benchmarks = read_json(at.case(case), missing={}).get("benchmarks") or []
    except InputError as error:
        raise EnergyError(str(error)) from error
    return [at.traces / output["filename"] for benchmark in benchmarks for output in benchmark.get("profilerOutputs") or []
            if isinstance(output, dict) and output.get("filename")]


def kept_of(earlier, launched):
    """An earlier run's measured entries of the cases this run did not launch; a dry entry never, as each process's dry pass reads every
    dry case again over its own dry.pftrace."""
    return {case: entry for case, entry in (earlier.get("cases") or {}).items() if case not in launched and entry.get("capture") != "dry"}


def merged(earlier, now, launched):
    """now's cases and those kept_of keeps; mixed when earlier's idleBaseline label is not now's."""
    kept = kept_of(earlier, launched)
    document = now | {"cases": (now.get("cases") or {}) | kept}
    if kept and earlier.get("idleBaseline") != now.get("idleBaseline"):
        document["idleBaseline"] = MIXED_BASELINE
    return document


def summarized(repetition, energy_json):
    """energy_summary from the process's energy.json: its cases, how many are valid, the invalid ones by reason, the window spread; a
    damaged file is an EnergyError, the guarded energy failure."""
    try:
        cases = (read_json(energy_json, missing={}).get("cases") or {}).values()
    except InputError as error:
        raise EnergyError(str(error)) from error
    if not cases:
        return
    reasons = [reason for case in cases if not case.get("valid") for reason in case.get("invalid") or []]
    windows = sorted(case["windowSeconds"] for case in cases if case.get("windowSeconds") is not None)
    spread = f"; window min/median/max {windows[0]:.2f}/{statistics.median(windows):.2f}/{windows[-1]:.2f} s" if windows else ""
    process_log.coded(f"energy_summary: process {repetition}: {len(cases)} cases, {sum(1 for case in cases if case.get('valid'))} valid"
                      + (f"; invalid: {skipped.counts(reasons)}" if reasons else "") + spread)
