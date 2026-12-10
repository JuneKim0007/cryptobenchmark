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

# what bounds a launch again: the gate's discard limit, the one relaunch of a short window, the reconnect wait; anything else run.launchRetries
DISCARDS, ONCE, RECONNECT = "discards", "once", "reconnect"


@dataclasses.dataclass(frozen=True)
class Again:
    bound: str
    # the launch's verdict that names it, and its rejected detail from the launch's process
    verdict: str | None = None
    detail: object = None


# every reason the loop launches a case again but a failed launch or a case rule's fail; a fail found after the hooks closed, or a gave-up
# case, is absent and measured again by the run's end check or a rerun (validation/absent.py), through run_of_case too
AGAIN = {
    "temperature_discarded": Again(DISCARDS, eq.HOT, lambda _process: "the run ended at or above the kept temperature"),
    "clock_capped": Again(DISCARDS, eq.CAPPED, lambda process: clocks.described(process.capped)),
    "short_window": Again(ONCE),
    "device_lost": Again(RECONNECT),
}
VERDICTS = {again.verdict: code for code, again in AGAIN.items() if again.verdict}
DISCARDED = frozenset(code for code, again in AGAIN.items() if again.bound == DISCARDS)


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
    gate, retries, discards, attempt, losses = plan.gate, plan.retries, [], None, 0
    # a short energy window is launched once more with more samples, outside the retries; a case sized by an earlier process starts at its count
    (arguments, asked), relaunched = plan.sizing.first(case) if plan.sizing else (plan.arguments, None), False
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
            losses += 1
            aside("device_lost", one_line(lost))
            again("device_lost")
            plan.reconnect.back(lost, f"the hold and launch of {case}", case, losses)
            continue
        losses = 0
        if verdict == dynamic_temperature.UNREADABLE:
            aside("temperature_unreadable", "no skin reading after the run")
            return case_failed.failure(case, "temperature_unreadable", case_failed.TEMPERATURE, "after the run")
        if verdict in VERDICTS:
            code = VERDICTS[verdict]
            aside(code, AGAIN[code].detail(process))
            discards.append(code)
            if len(discards) >= gate.discard_limit:
                return gate.discard_limit_reached(case, discards)
            again(code)
            continue
        result = rules.Result(run, case, pulled, asked)
        findings = [] if failure else rules.check_case(result, plan.expectation.planned(paths.RunTree(plan.unit).preparation.prepared))
        failed = rules.failed(findings)
        if not failure and not failed:
            for finding in findings:
                process_log.coded(f"{finding.code}: {finding.detail}")
            more = plan.sizing.sized(process, case, pulled, asked, relaunched) if plan.sizing else None
            if more:
                short.append(pulled.read_bytes())
                again("short_window")
                arguments, asked, relaunched = plan.sizing.arguments(more), more, True
                continue
            return None
        if failed:
            rejected.moved(plan.unit, result, attempt, failed)
        reason = failure or case_failed.failure(case, failed[0].code, case_failed.RULE, failed[0].detail)
        code = failure and plan.reconnect.retried(lambda: plan.refused(case), "the skip record read")
        if code:
            return case_failed.failure(case, code, case_failed.SKIPPED)
        if retries == 0:
            return reason
        retries -= 1
        again(reason.code)
        process_log.coded(f"case_retried: {one_line(reason.line)}; {retries} retries left")
