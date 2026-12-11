"""The only place a timed run of a case starts: each attempt is held for temperature, launched between the hooks, then judged."""
import collections, dataclasses

from cryptobench.shared.device.adb import DeviceLost
from cryptobench.shared.device import clocks
from cryptobench.shared import paths
from cryptobench.shared.errors.line import one_line
from cryptobench.stages.measurement.session import case_isolation, dynamic_temperature, failed as case_failed
from cryptobench.stages.measurement.validation import rejected, rules
from cryptobench.stages.measurement import start_margin as eq
from cryptobench.shared.log.crypto_log import process_log

# what bounds a launch again: the gate's discard limit, run.launchRetries; a lost device is waited for, a short window sized once (window.py)
DISCARDS, RETRIES = "discards", "retries"
LOST, SHORT = "device_lost", "short_window"
# a launch the gate kept that ended hot or capped: its code and rejected detail; a fail found after the hooks closed, or a gave-up case, is
# absent and measured again by the run's end or a rerun (validation/absent.py), through here too
VERDICTS = {eq.HOT: (case_failed.TEMPERATURE_DISCARDED, lambda _process: "the run ended at or above the kept temperature"),
            eq.CAPPED: (case_failed.CLOCK_CAPPED, lambda process: clocks.described(process.capped))}
DISCARDED = frozenset(code for code, _ in VERDICTS.values())


@dataclasses.dataclass
class Budget:
    """The codes one case spent of each bound; spend(bound, code) says whether it is launched again. limits: each bound's launches that
    end that way, the one giving the case up counted."""
    limits: dict
    spent: dict = dataclasses.field(default_factory=lambda: collections.defaultdict(list))

    @classmethod
    def of(cls, plan):
        return cls({DISCARDS: plan.gate.discard_limit, RETRIES: plan.retries + 1})

    def spend(self, bound, code):
        self.spent[bound].append(code)
        return len(self.spent[bound]) < self.limits[bound]

    @property
    def left(self):
        return self.limits[RETRIES] - 1 - len(self.spent[RETRIES])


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
    """None, or the case's Failure; short takes the bytes of a window launched again for being short. Heat, or a core capped at either end,
    discards the run and measures it again; a lost device is waited for, a launch that comes back ending its run of losses, and the same case
    held and launched again; an attempt that fails a rule (validation/rules.py), ends hot, capped or unreadable, or loses the device moves to
    rejected/. Every launch again is one process.relaunched entry."""
    budget, run, losses = Budget.of(plan), rejected.run_of(plan.unit, process.into, process.repetition), 0
    # a case sized by an earlier process starts at its count
    arguments, asked = plan.sizing.first(case) if plan.sizing else (plan.arguments, None)
    aside = lambda code, detail: rejected.moved(plan.unit, rules.Result(run, case, pulled), attempt,
                                                [rules.Finding(code, rules.CASE, run, case, detail, rules.FAIL)])
    again = lambda code: process.relaunch(case, attempt, code)
    while True:
        attempt = process.launched(case)
        try:
            if not plan.gate.hold(case):
                return case_failed.failure(case, "temperature_unreadable", case_failed.TEMPERATURE)
            # the gate's start reading goes to the Thermal hook and its end reading comes back for the verdict, so a run is read once at each end
            process.start_reading, process.end_reading, process.capped = plan.gate.take_start(), None, None
            failure = hooked_case(process, case, hooks, lambda: case_isolation.launch_case(device, plan.test_class, arguments, case, pulled))
            verdict = plan.gate.verdict(case, process.end_reading, process.capped) if not failure else eq.IGNORED
        except DeviceLost as lost:
            losses += 1
            aside(LOST, one_line(lost))
            again(LOST)
            plan.reconnect.back(lost, f"the hold and launch of {case}", case, losses)
            continue
        losses = 0
        if verdict == dynamic_temperature.UNREADABLE:
            aside("temperature_unreadable", "no skin reading after the run")
            return case_failed.failure(case, "temperature_unreadable", case_failed.TEMPERATURE, "after the run")
        if verdict in VERDICTS:
            code, detail = VERDICTS[verdict]
            aside(code, detail(process))
            if not budget.spend(DISCARDS, code):
                return plan.gate.discard_limit_reached(case, budget.spent[DISCARDS])
            again(code)
            continue
        result = rules.Result(run, case, pulled, asked)
        findings = [] if failure else rules.check_case(result, plan.expectation.planned(paths.RunTree(plan.unit).preparation.prepared))
        failed = rules.failed(findings)
        if not failure and not failed:
            for finding in findings:
                process_log.coded(f"{finding.code}: {finding.detail}")
            more = plan.sizing.sized(process, case, pulled, asked, bool(short)) if plan.sizing else None
            if not more:
                return None
            short.append(pulled.read_bytes())
            again(SHORT)
            arguments, asked = plan.sizing.arguments(more), more
            continue
        if failed:
            rejected.moved(plan.unit, result, attempt, failed)
        reason = failure or case_failed.failure(case, failed[0].code, case_failed.RULE, failed[0].detail)
        code = failure and plan.reconnect.retried(lambda: plan.refused(case), "the skip record read")
        if code:
            return case_failed.failure(case, code, case_failed.SKIPPED)
        if not budget.spend(RETRIES, reason.code):
            return reason
        again(reason.code)
        process_log.coded(f"case_retried: {one_line(reason.line)}; {budget.left} retries left")
