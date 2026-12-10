"""The only place a timed run of a case starts: each attempt is held for temperature, launched between the hooks, then judged."""
import collections, dataclasses, pathlib

from cryptobench.shared.device.adb import DeviceLost
from cryptobench.shared.device import clocks
from cryptobench.shared import paths
from cryptobench.shared.errors.line import one_line
from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature, failed as case_failed
from cryptobench.stages.measurement.validation import rejected, rules
from cryptobench.stages.measurement import start_margin as eq
from cryptobench.shared.log.crypto_log import process_log

# what bounds a launch again: the gate's discard limit, the one relaunch of a short window, the reconnect wait, run.launchRetries
DISCARDS, ONCE, RECONNECT, RETRIES = "discards", "once", "reconnect", "retries"


@dataclasses.dataclass(frozen=True)
class Again:
    code: str | None
    bound: str
    # the launch's verdict that names it, and its rejected detail from the launch's process
    verdict: str | None = None
    detail: object = None


# every reason the loop launches a case again, its bound read by Budget.spend; a failed launch or a case rule's fail is OTHER. A fail found
# after the hooks closed, or a gave-up case, is absent and measured again by the run's end or a rerun (validation/absent.py), through here too
HOT = Again("temperature_discarded", DISCARDS, eq.HOT, lambda _process: "the run ended at or above the kept temperature")
CAPPED = Again("clock_capped", DISCARDS, eq.CAPPED, lambda process: clocks.described(process.capped))
SHORT = Again("short_window", ONCE)
LOST = Again("device_lost", RECONNECT)
AGAIN = (HOT, CAPPED, SHORT, LOST)
OTHER = Again(None, RETRIES)
VERDICTS = {again.verdict: again for again in AGAIN if again.verdict}
DISCARDED = frozenset(again.code for again in AGAIN if again.bound == DISCARDS)


@dataclasses.dataclass
class Budget:
    """What one case has used of each bound; spend(row) says whether it is launched again, by that Again row's bound, never by a failure's
    code. limits: each bound's launches again; back(lost, losses): the reconnect wait. A launch that comes back ends a run of losses."""
    limits: dict
    back: object
    used: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    discarded: list = dataclasses.field(default_factory=list)
    losses: int = 0

    @classmethod
    def of(cls, plan, case):
        return cls({DISCARDS: plan.gate.discard_limit, ONCE: 1, RETRIES: plan.retries},
                   lambda lost, losses: plan.reconnect.back(lost, f"the hold and launch of {case}", case, losses))

    def spend(self, again, lost=None):
        """Returns once the device is back for RECONNECT; DeviceGone past the wait or reconnect.SAME_CASE_LOSSES losses in a row."""
        if again.bound == RECONNECT:
            self.losses += 1
            self.back(lost, self.losses)
            return True
        self.losses = 0
        self.discarded += [again.code] if again.bound == DISCARDS else []
        self.used[again.bound] += 1
        # the gate's discard limit counts the discard that gives the case up
        return self.used[again.bound] + (again.bound == DISCARDS) <= self.limits[again.bound]

    @property
    def left(self):
        return self.limits[RETRIES] - self.used[RETRIES]


def hooked_case(process, case, hooks, run_case):
    """A hook that fails around a case costs that case its result, a hook Failure, never the session; the hooks it started still close."""
    started, failure = [], None
    for hook in hooks:
        try:
            hook.before_case(process, case)
        except DeviceLost:
            raise
        except Exception as error:
            failure = hook_failed(case, hook, "before_case", error)
            break
        started.append(hook)
    failure = failure or run_case()
    for hook in reversed(started):
        try:
            hook.after_case(process, case, failure)
        except DeviceLost:
            raise
        except Exception as error:
            failure = failure or hook_failed(case, hook, "after_case", error)
    return failure


def hook_failed(case, hook, step, error):
    return case_failed.failure(case, "hook_failed", case_failed.HOOK, f"{type(hook).__name__}.{step}: {type(error).__name__}: {one_line(error)}")


def run_of_case(device, plan, process, case, hooks, pulled):
    """None, or the case's Failure; a short energy window whose relaunch fails every retry keeps its short result (decision 32)."""
    launches = Launches(device, plan, process, case, hooks, pulled)
    failure = launches.attempts()
    if failure and launches.short:
        pulled.write_bytes(launches.short[0])
        plan.sizing.kept_short(process, case, failure)
        return None
    return failure


@dataclasses.dataclass
class Launches:
    """One case's launches in its process; short takes the bytes of a window launched again for being short."""
    device: object
    plan: object
    process: object
    case: str
    hooks: list
    pulled: pathlib.Path
    short: list = dataclasses.field(default_factory=list)

    def __post_init__(self):
        self.budget, self.attempt = Budget.of(self.plan, self.case), None
        self.run = rejected.run_of(self.plan.unit, self.process.into, self.process.repetition)
        # a case sized by an earlier process starts at its count
        self.arguments, self.asked = self.plan.sizing.first(self.case) if self.plan.sizing else (self.plan.arguments, None)

    def attempts(self):
        """None, or the case's Failure. Heat, or a core capped at either end, discards the run and measures it again; a lost device is
        waited for and the same case held and launched again; an attempt that fails a rule (validation/rules.py), ends hot, capped or
        unreadable, or loses the device moves to rejected/. Every launch again is one process.relaunched entry."""
        while True:
            self.attempt = self.process.launched(self.case)
            try:
                if not self.plan.gate.hold(self.case):
                    return case_failed.failure(self.case, "temperature_unreadable", case_failed.TEMPERATURE)
                # the gate's start reading goes to the Thermal hook and its end reading comes back for the verdict, so a run is read once at each end
                self.process.start_reading, self.process.end_reading, self.process.capped = self.plan.gate.take_start(), None, None
                failure = hooked_case(self.process, self.case, self.hooks, lambda: case_isolation.launch_case(
                    self.device, self.plan.test_class, self.arguments, self.case, self.pulled))
                verdict = self.plan.gate.verdict(self.case, self.process.end_reading, self.process.capped) if not failure else eq.IGNORED
            except DeviceLost as lost:
                self.aside(LOST.code, one_line(lost))
                self.again(LOST.code)
                self.budget.spend(LOST, lost)
                continue
            if verdict == dynamic_temperature.UNREADABLE:
                self.aside("temperature_unreadable", "no skin reading after the run")
                return case_failed.failure(self.case, "temperature_unreadable", case_failed.TEMPERATURE, "after the run")
            if verdict in VERDICTS:
                row = VERDICTS[verdict]
                self.aside(row.code, row.detail(self.process))
                if not self.budget.spend(row):
                    return self.plan.gate.discard_limit_reached(self.case, self.budget.discarded)
                self.again(row.code)
                continue
            done, outcome = self.judged(failure)
            if done:
                return outcome

    def judged(self, failure):
        """(done, None or the Failure) of a launch the gate kept: a pass, a short window launched once more, a final skip, a retry."""
        result = rules.Result(self.run, self.case, self.pulled, self.asked)
        findings = [] if failure else rules.check_case(result, self.plan.expectation.planned(paths.RunTree(self.plan.unit).preparation.prepared))
        failed = rules.failed(findings)
        if not failure and not failed:
            for finding in findings:
                process_log.coded(f"{finding.code}: {finding.detail}")
            more = self.plan.sizing.sized(self.process, self.case, self.pulled, self.asked, bool(self.budget.used[SHORT.bound])) if self.plan.sizing else None
            if not (more and self.budget.spend(SHORT)):
                return True, None
            self.short.append(self.pulled.read_bytes())
            self.again(SHORT.code)
            self.arguments, self.asked = self.plan.sizing.arguments(more), more
            return False, None
        if failed:
            rejected.moved(self.plan.unit, result, self.attempt, failed)
        reason = failure or case_failed.failure(self.case, failed[0].code, case_failed.RULE, failed[0].detail)
        code = failure and self.plan.reconnect.retried(lambda: self.plan.refused(self.case), "the skip record read")
        if code:
            return True, case_failed.failure(self.case, code, case_failed.SKIPPED)
        if not self.budget.spend(OTHER):
            return True, reason
        self.again(reason.code)
        process_log.coded(f"case_retried: {one_line(reason.line)}; {self.budget.left} retries left")
        return False, None

    def aside(self, code, detail):
        rejected.moved(self.plan.unit, rules.Result(self.run, self.case, self.pulled), self.attempt,
                       [rules.Finding(code, rules.CASE, self.run, self.case, detail, rules.FAIL)])

    def again(self, code):
        self.process.relaunch(self.case, self.attempt, code)
