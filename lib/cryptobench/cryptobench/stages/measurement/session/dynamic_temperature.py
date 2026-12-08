"""The thermal gate's facade, one session per pass and scope: the launch loop asks it what to do; it reads the phone and applies the equations, always in this order:
settings -> margin -> start limit -> hold -> run -> verdict -> next margin -> record."""
import dataclasses, itertools

from cryptobench.stages.measurement import thermal
from cryptobench.shared.device import clocks
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.results import skipped
from cryptobench.stages.measurement.session import failed as case_failed
from cryptobench.stages.measurement.session.gate_history import GateHistory
from cryptobench.stages.measurement import start_margin as eq
from cryptobench.shared.errors.coded import Coded
from cryptobench.shared.errors.glossary import STOP
from cryptobench.shared.errors.policy import resolve
from cryptobench.shared.settings.effective_view import RUN_GATE, GateView, gate_scopes
from cryptobench.shared.wait import until as waiting

SECONDS_PER_MINUTE = 60
UNREADABLE = "unreadable"


class Terminated(Coded):
    """Ends the whole benchmark; never a DeviceError, which the warm-up and the energy steps catch."""


@dataclasses.dataclass(frozen=True)
class Settings:
    kept: float
    poll: int
    terminate: int
    discard_limit: int
    on_discard_limit: str
    read_retries: int
    read_retry_seconds: int
    rule: eq.StartMarginRule

    @classmethod
    def of(cls, document, base=RUN_GATE):
        """The gate block at base in effective.yaml (run.thermalGate or a pass's), every key :config writes read through required;
        on_discard_limit is the action its onDiscardLimit names (codes.yaml temperature_discard_limit values), any other value refused."""
        gate = GateView(document, base)
        initial = gate.initial
        rule = (eq.StartMarginRule(initial, gate.backoff, gate.maximum, gate.clean_runs, gate.recovery)
                if gate.dynamic else eq.StartMarginRule(initial, 1, initial, 1, 0))
        return cls(gate.kept, gate.poll_seconds, gate.terminate_seconds, gate.discard_limit,
                   resolve("temperature_discard_limit", gate.on_discard_limit, f"{base}.onDiscardLimit"), gate.read_retries, gate.read_retry_seconds, rule)


class Off:
    """No gate: every caller keeps the same calls."""

    discard_limit = None

    def __init__(self):
        self.history = GateHistory()

    def hold(self, _case):
        return True

    def take_start(self):
        return None

    def verdict(self, _case, _end=None, _capped=None):
        return eq.IGNORED


class DynamicTemperature:
    """One session's start margin, shared by every case; a pass builds its own."""

    def __init__(self, device, settings, sensors, label, base=RUN_GATE):
        self.device, self.settings, self.label = device, settings, label
        self.margin, self.started = eq.first_margin(settings.rule), None
        self.history = GateHistory(label, {"sensors": list(sensors), "kept": settings.kept, "from": base})

    def limit(self):
        return eq.start_limit(self.settings.kept, self.margin)

    def readable(self, read):
        """read, then thermal.poll every readRetrySeconds while unreadable, readRetries times at most."""
        reading = read(self.device)
        for _ in range(self.settings.read_retries):
            if reading.skin:
                break
            waiting.SYSTEM.sleep(self.settings.read_retry_seconds)
            reading = thermal.poll(self.device)
        return reading

    def cool(self, reading):
        """An unreadable reading is never cool."""
        return bool(reading.skin) and reading.skin[1] <= self.limit() and (reading.status or 0) <= 0

    def hold(self, case):
        """True once the phone may start this run; False when its temperature cannot be read; Terminated past pollTerminateSeconds."""
        self.started, clock = None, waiting.SYSTEM
        began, reading, limit = clock.monotonic(), self.readable(thermal.read), self.limit()
        if not reading.skin:
            process_log.coded(f"temperature_unreadable: {case}: {reading.reason or 'no skin sensor in this reading'}")
            return False
        if self.cool(reading):
            self.history.passed(case, limit, 0.0)
            self.started = reading
            return True
        poll = self.settings.poll
        process_log.progress("gate", f"{case}: {reading.skin[1]:.1f} C, start limit {limit:.2f} C => waiting, reading it every {poll} s")

        def readings():
            """The hot reading first, then a poll per call; a progress line at most once a minute."""
            said = clock.monotonic()
            yield reading
            for count in itertools.count(1):
                latest = self.readable(thermal.poll)
                if clock.monotonic() - said >= SECONDS_PER_MINUTE and not self.cool(latest):
                    said = clock.monotonic()
                    process_log.progress("gate", f"{case}: poll {count}: " + (f"{latest.skin[1]:.1f} C, waiting" if latest.skin else "unreadable, not a pass, waiting"))
                yield latest
        stream, spent = readings(), clock.monotonic() - began
        waited = waiting.until(lambda: next(stream), self.cool, poll, max(0.0, self.settings.terminate - spent), clock)
        seconds = spent + waited.seconds
        if not waited.met:
            raise Terminated(f"temperature_gate_timeout: {case}: {self.label}: still above {limit:.2f} C after {seconds:.0f} s; benchmark stopped")
        process_log.progress("gate", f"{case}: passed at {waited.value.skin[1]:.1f} C after {seconds:.0f} s")
        self.history.passed(case, limit, seconds)
        return True

    def take_start(self):
        started, self.started = self.started, None
        return started

    def verdict(self, case, end=None, capped=None):
        """The finished run, judged on its end reading when readable: hot widens the margin and is discarded, clean may narrow it,
        an unreadable end says nothing about heat; a cool run that started or ended with a core capped is discarded, the margin kept."""
        reading = end if end is not None and end.skin else self.readable(thermal.poll)
        if not reading.skin:
            process_log.coded(f"temperature_unreadable: {case}: after the run; run discarded, moving to the next case")
            return UNREADABLE
        outcome = eq.HOT if reading.skin[1] >= self.settings.kept else eq.CAPPED if capped and any(capped.values()) else eq.CLEAN
        self.margin = eq.next_margin(self.margin, outcome, self.settings.rule)
        if outcome != eq.CLEAN:
            self.history.discarded(case)
        if outcome == eq.HOT:
            process_log.coded(f"temperature_discarded: {case}: ended at {reading.skin[1]:.1f} C, at or above {self.settings.kept:.1f} C; start margin now "
                              f"{self.margin.celsius:.2f} C; measuring again")
        if outcome == eq.CAPPED:
            process_log.coded(f"clock_capped: {case}: {clocks.described(capped)}; measuring again")
        return outcome

    @property
    def discard_limit(self):
        return self.settings.discard_limit

    def discard_limit_reached(self, case, codes):
        """codes: each discard's code, named in the detail so a limit reached by caps does not read as heat."""
        detail = f"{len(codes)} runs discarded ({skipped.counts(codes)})"
        line = f"temperature_discard_limit: {case}: {detail}"
        if self.settings.on_discard_limit == STOP:
            raise Terminated(line + "; benchmark stopped")
        process_log.coded(line + "; moving to the next case")
        return case_failed.failure(case, "temperature_discard_limit", case_failed.TEMPERATURE, detail)


@dataclasses.dataclass(frozen=True)
class Gate:
    """What the startup probe decided: each gate scope's settings; each pass and the warm-up ask it for their own session."""
    device: object
    settings: dict
    sensors: tuple

    def session(self, label, base=RUN_GATE):
        """base: the scope effective_view.scoped chose; a scope the run does not set is Off."""
        settings = self.settings.get(base)
        return DynamicTemperature(self.device, settings, self.sensors, label, base) if settings else Off()


def opened(device, document):
    """The one startup decision, one line per gate scope; a device that cannot report temperature still runs."""
    scopes = gate_scopes(document)
    if not scopes:
        process_log.coded(f"thermal_gate_off: {RUN_GATE} is not set; cases start as soon as the last one ends")
        return Gate(device, {}, ())
    capability = thermal.capability(device)
    if not capability.available:
        process_log.coded(f"temperature_unpollable: {capability.reason}; running without it")
        return Gate(device, {}, ())
    settings = {base: Settings.of(document, base) for base in scopes}
    for base, one in settings.items():
        scope = "" if base == RUN_GATE else f" for {base}"
        process_log.progress("gate", f"TEMPERATURE GATE SET{scope}: kept {one.kept:.1f} C on {', '.join(capability.sensors)}; a run starts at or below {eq.start_limit(one.kept, eq.first_margin(one.rule)):.2f} C, is discarded if it ends at or above {one.kept:.1f} C")
    return Gate(device, settings, capability.sensors)
