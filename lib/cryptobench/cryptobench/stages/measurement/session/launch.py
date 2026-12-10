"""The only place a timed run of a case starts: each attempt is held for temperature, launched between the hooks, then judged."""
import dataclasses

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
    """What one case has left of each bound; spend(row) says whether it is launched again, by that Again row's bound, never by a failure's
    code. A launch that comes back ends a run of device losses."""
    plan: object
    case: str
    left: int
    discarded: list = dataclasses.field(default_factory=list)
    used: set = dataclasses.field(default_factory=set)
    losses: int = 0

    def spend(self, again, lost=None):
        if again.bound != RECONNECT:
            self.losses = 0
        return getattr(self, again.bound)(again, lost)

    def spent(self, again):
        """A ONCE row already launched again."""
        return again in self.used

    def discards(self, again, _lost):
        self.discarded.append(again.code)
        return len(self.discarded) < self.plan.gate.discard_limit

    def once(self, again, _lost):
        fresh = again not in self.used
        self.used.add(again)
        return fresh

    def reconnect(self, _again, lost):
        """Returns once the device is back; DeviceGone past the wait or reconnect.SAME_CASE_LOSSES losses in a row."""
        self.losses += 1
        self.plan.reconnect.back(lost, f"the hold and launch of {self.case}", self.case, self.losses)
        return True

    def retries(self, _again, _lost):
        if not self.left:
            return False
        self.left -= 1
        return True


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
    short = []
    failure = attempts(device, plan, process, case, hooks, pulled, short)
    if failure and short:
        pulled.write_bytes(short[0])
        plan.sizing.kept_short(process, case, failure)
        return None
    return failure


def attempts(device, plan, process, case, hooks, pulled, short):
    """None, or the case's Failure. Heat, or a core capped at either end, discards the run and measures it again; a lost device is waited
    for and the same case held and launched again; a case the device's preparation skipped with a final code is case_skipped, never
    launched again; an attempt that fails a rule (validation/rules.py), ends hot, capped or unreadable, or loses the device moves to
    rejected/; a rule failure, like any other, is retried, then the next case goes on. Every launch again is one process.relaunched entry;
    short takes the bytes of a window launched again for being short."""
    gate, budget, attempt = plan.gate, Budget(plan, case, plan.retries), None
    # a case sized by an earlier process starts at its count
    arguments, asked = plan.sizing.first(case) if plan.sizing else (plan.arguments, None)
    again = lambda code: process.relaunch(case, attempt, code)
    run = rejected.run_of(plan.unit, process.into, process.repetition)
    aside = lambda code, detail: rejected.moved(plan.unit, rules.Result(run, case, pulled), attempt,
                                                [rules.Finding(code, rules.CASE, run, case, detail, rules.FAIL)])
    while True:
        attempt = process.launched(case)
        try:
            if not gate.hold(case):
                return case_failed.failure(case, "temperature_unreadable", case_failed.TEMPERATURE)
            # the gate's start reading goes to the Thermal hook and its end reading comes back for the verdict, so a run is read once at each end
            process.start_reading, process.end_reading, process.capped = gate.take_start(), None, None
            failure = hooked_case(process, case, hooks, lambda: case_isolation.launch_case(device, plan.test_class, arguments, case, pulled))
            verdict = gate.verdict(case, process.end_reading, process.capped) if not failure else eq.IGNORED
        except DeviceLost as lost:
            aside(LOST.code, one_line(lost))
            again(LOST.code)
            budget.spend(LOST, lost)
            continue
        if verdict == dynamic_temperature.UNREADABLE:
            aside("temperature_unreadable", "no skin reading after the run")
            return case_failed.failure(case, "temperature_unreadable", case_failed.TEMPERATURE, "after the run")
        if verdict in VERDICTS:
            row = VERDICTS[verdict]
            aside(row.code, row.detail(process))
            if not budget.spend(row):
                return gate.discard_limit_reached(case, budget.discarded)
            again(row.code)
            continue
        result = rules.Result(run, case, pulled, asked)
        findings = [] if failure else rules.check_case(result, plan.expectation.planned(paths.RunTree(plan.unit).preparation.prepared))
        failed = rules.failed(findings)
        if not failure and not failed:
            for finding in findings:
                process_log.coded(f"{finding.code}: {finding.detail}")
            more = plan.sizing.sized(process, case, pulled, asked, budget.spent(SHORT)) if plan.sizing else None
            if more and budget.spend(SHORT):
                short.append(pulled.read_bytes())
                again(SHORT.code)
                arguments, asked = plan.sizing.arguments(more), more
                continue
            return None
        if failed:
            rejected.moved(plan.unit, result, attempt, failed)
        reason = failure or case_failed.failure(case, failed[0].code, case_failed.RULE, failed[0].detail)
        code = failure and plan.reconnect.retried(lambda: plan.refused(case), "the skip record read")
        if code:
            return case_failed.failure(case, code, case_failed.SKIPPED)
        if not budget.spend(OTHER):
            return reason
        again(reason.code)
        process_log.coded(f"case_retried: {one_line(reason.line)}; {budget.left} retries left")
