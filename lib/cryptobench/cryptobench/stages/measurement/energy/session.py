"""Perfetto sessions on the device for energy; rails are read by apps/benchmark-runner/energy, this only starts, stops and pulls."""
import contextlib

from cryptobench.shared import paths
from cryptobench.shared.device import captures, instrumentation, reconnect
from cryptobench.shared.device.adb import NO_DEFAULT_PROFILER, DeviceError
from cryptobench.shared.device.plan import plan_pulls

TRACES, SCRATCH = paths.DeviceDirs.TRACES, paths.DeviceDirs.SCRATCH
# a busy spinner outlasts its reading by this, perfetto's start before its duration counts; $SECONDS counts whole seconds
SPIN_MARGIN_SECONDS = 2


class EnergySession:

    def __init__(self, device, waits=reconnect.Off()):
        self.device, self.waits, self.running = device, waits, set()

    def pull_traces(self, into, fresh=True):
        """fresh: the folder starts empty; else traces already pulled stay and only new names are added."""
        into.mkdir(parents=True, exist_ok=True)
        if fresh:
            for stale in into.glob("*.perfetto-trace"):
                stale.unlink()
        names = [n for n in self.device.shell(f"ls {self.device.media}").split() if n.endswith(".perfetto-trace")]
        for name in names:
            if not (into / name).is_file():
                self.device.pull(f"{self.device.media}/{name}", into / name)
        return len(list(into.glob("*.perfetto-trace")))

    def perfetto(self, config, remote):
        """config pushed to the scratch folder; the command that records it into remote, before its options."""
        self.device.run("push", str(config), f"{SCRATCH}/{config.name}")
        return f"cat {SCRATCH}/{config.name} | perfetto --txt -c - -o {remote}"

    def record(self, config, remote, busy=None):
        """busy: the reading's seconds, one spinner per core for them; each ends by itself after the margin if the shell dies before its kill."""
        session = f"{self.perfetto(config, remote)} >/dev/null 2>&1"
        if busy:
            session = (f"pids=; for i in $(seq $(nproc)); do (end=$((SECONDS + {busy + SPIN_MARGIN_SECONDS})); while [ $SECONDS -lt $end ]; do :; done) & pids=\"$pids $!\"; done; "
                       f"{session}; kill $pids")
        self.device.shell(session)

    def reading(self, config, local, busy=None):
        """No session of this run runs beside an idle or busy reading."""
        remote = f"{TRACES}/{local.name}"
        self.cleared()
        self.record(config, remote, busy=busy)
        self.fetched(remote, local)

    def fetched(self, remote, local):
        """A finished session's trace pulled, then removed from the device."""
        self.device.pull(remote, local)
        self.device.shell(f"rm -f {remote}")

    def dry_pass(self, config, trace, calls, preparation, test_class="EnergyDryBenchmark"):
        """No Jetpack trace runs in this pass, so none kills the host session; the instrumentation's output."""
        remote, dry = f"{TRACES}/{trace.name}", f"{self.device.files}/{paths.ENERGY_DRY}"
        row = instrumentation.Instrumented(test_class, cleared=(dry,), pulled=((dry, calls), *plan_pulls(self.device, preparation)))
        output = instrumentation.run(self.device, self.waits, row, *NO_DEFAULT_PROFILER, during=lambda: self.traced(config, remote))
        self.waits.retried(lambda: self.fetched(remote, trace), "the dry trace pull")
        return output

    @contextlib.contextmanager
    def traced(self, config, remote):
        printed = self.device.shell(f"{self.perfetto(config, remote)} --background-wait")
        started = next((token for token in reversed(printed.split()) if token.isdigit()), None)
        if started is None:
            raise DeviceError(f"perfetto did not start: {printed.strip()}")
        self.running.add(started)
        try:
            yield
        finally:
            self.running.discard(started)
            captures.stopped(self.device, [started])

    def cleared(self):
        """Every perfetto session but those traced runs."""
        captures.stale_stopped(self.device, self.running)
