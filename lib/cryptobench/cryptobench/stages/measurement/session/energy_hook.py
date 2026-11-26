"""Session hook: the energy source's window around a process, its traces, dry pass and joules."""
import contextlib

from cryptobench.stages.measurement.energy import steps as energy_stage
from cryptobench.stages.measurement.session.measure import Hooks
from cryptobench.shared import paths
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.warn import warn


class EnergyCapture(Hooks):
    """The window spans the device run; a failed energy step costs that process its energy, never its timing."""

    def __init__(self, source, session, captures, discovery, preparation, problems, dry_pass, timed, min_window=None):
        self.source, self.session, self.captures, self.min_window = source, session, captures, min_window
        self.discovery, self.preparation, self.problems = discovery, preparation, problems
        self.dry_pass, self.timed, self.stack, self.energy_on = dry_pass, timed, None, False

    def before_process(self, process):
        paths.Measurement(process.into).energy.unlink(missing_ok=True)
        paths.Measurement(process.into).rails_trace.unlink(missing_ok=True)
        for stale in paths.Measurement(process.into).traces.glob("*.perfetto-trace"):
            stale.unlink()
        self.stack, self.energy_on = contextlib.ExitStack(), False
        step = lambda: self.open(process.into)
        energy_stage.guarded(self.problems, step) if self.timed else step()

    def open(self, into):
        # a measured window that does not start still pulls each case's trace: each case is then not_measured
        self.energy_on = "measured" in self.captures
        self.stack.enter_context(self.source.window(self.session, into, self.captures))
        self.energy_on = True

    def before_case(self, _process, _case):
        if self.energy_on and "measured" in self.captures and self.timed:
            energy_stage.guarded(self.problems, self.session.cleared)

    def abandon(self, _process):
        try:
            self.stack.close()
        except Exception as error:  # the process's own error goes on; a session left running is the next one's clear
            warn(f"energy_failed: {one_line(error)}", self.problems)

    def after_case(self, process, case, _failure):
        """A case's own process may remove the earlier cases' traces on the device, so each case's trace is pulled at once."""
        if self.energy_on and "measured" in self.captures and self.timed:
            expected = process.cases.index(case) + 1
            pulled = []
            energy_stage.guarded(self.problems, lambda: pulled.append(self.session.pull_traces(paths.Measurement(process.into).traces, fresh=False)))
            count = pulled[0] if pulled else 0
            print(f"traces:    {case}: {count} pulled" + ("" if count >= expected else f", {expected} expected"))

    def after_process(self, process):
        if not self.energy_on:
            return
        step = lambda: self.closed(process)
        energy_stage.guarded(self.problems, step) if self.timed else step()
        self.joules(process)

    def closed(self, process):
        """Timed, each step inside is guarded, so only the window's own close can fail here."""
        with self.stack:
            if "measured" in self.captures and self.timed:
                energy_stage.guarded(self.problems, lambda: print(f"traces:    {self.session.pull_traces(paths.Measurement(process.into).traces, fresh=False)} pulled"))
            if "dry" in self.captures:
                self.dry_pass(process.into, guarded=self.timed)

    def joules(self, process):
        energy_stage.guarded(self.problems, lambda: self.written(process, paths.Measurement(process.into).energy))

    def written(self, process, out):
        """energy.json from this process's traces into out; run again, unguarded, after the end idle reading."""
        at = paths.Measurement(process.into)
        self.source.joules(self.captures, paths.Discovery(self.discovery).energy, self.preparation, process.data, at.traces, at.energy_dry,
                           self.min_window, out)
