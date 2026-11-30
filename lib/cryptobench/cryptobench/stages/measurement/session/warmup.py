"""run.warmup: a pre-flight run of a few cases before the first pass of a device run; its output is deleted, never pulled or converted."""
import time

from cryptobench.shared.settings.effective_view import RunView
from cryptobench.shared.device import instrumentation, timeouts
from cryptobench.stages.measurement.session import case_isolation
from cryptobench.stages.measurement.session import failed as case_failed, passes
from cryptobench.stages.measurement.session.measure import COUNTED
from cryptobench.stages.measurement import thermal
from cryptobench.shared.device.adb import DeviceError, DeviceLost
from cryptobench.shared.device.plan import clear_outputs
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.crypto_log import process_log

WARMUP_PASS = "warmup"   # PassArguments: any pass but energy and allocation captures no energy


def settings(document):
    view = RunView(document)
    return view.warmup_iterations, view.warmup_jobs, view.warmup_cases


def matches(job, case):
    """A job is one effective entry :config resolved from run.warmup.jobs; its prepared cases carry the same names."""
    return (job["provider"], job["type"], job["name"], job.get("group")) == (case.get("provider"), case.get("type"), case.get("algorithm"), case.get("group"))


def chosen(planned, cases, jobs, count):
    """The planned ids the jobs select, in plan order; no job means the plan's first count (run.warmup.cases)."""
    if not jobs:
        return planned[:count]
    by_id = {case["id"]: case for case in cases}
    return [case for case in planned if any(matches(rule, by_id.get(case, {})) for rule in jobs)]


def off(document):
    if settings(document)[0] == 0:
        process_log.progress("warm-up", "off (run.warmup.iterations 0)")
        return True
    return False


def run(device, test_class, arguments, planned, cases, document, gate, skipped, problems):
    """One process over the chosen cases; a failure warns into problems and the session goes on. skipped(): the device's final skips by case id
    (skips.py); a chosen case among them is left out and the choice made again. Returns the cases it warmed."""
    if off(document):
        return []
    iterations, jobs, count = settings(document)
    left_out = {case: code for case, code in skipped().items() if case in planned}
    while True:
        selected = chosen([case for case in planned if case not in left_out], cases, jobs, count)
        if not selected:
            process_log.coded("warmup_skipped: run.warmup.jobs select no planned case" + (" that prepares" if left_out else "") + "; measuring without a warm-up")
            return []
        warmed = once(device, test_class, arguments, selected, iterations, gate, left_out, skipped, problems)
        if warmed is not None:
            return warmed


def once(device, test_class, arguments, selected, iterations, gate, left_out, skipped, problems):
    """The warmed cases; [] after a failure; None when every chosen case was a final skip, now in left_out."""
    if not gate.hold("warm-up"):
        process_log.coded("warmup_skipped: temperature_unreadable; measuring without a warm-up")
        return []
    before, started = thermal.read(device), time.monotonic()
    named = ("-e", case_isolation.CASE_ARGUMENT, ",".join(selected), "-e", passes.PASS_ARGUMENT, WARMUP_PASS, "-e", passes.SAMPLES_ARGUMENT, str(iterations))
    output = ""
    row = instrumentation.Instrumented(test_class)
    try:
        output, failed = instrumentation.once(device, row, *arguments, *named, step="case"), None
    except DeviceLost:
        raise
    except instrumentation.Failed as error:
        output, failed = error.output, device.report(error.output)
    except (DeviceError, timeouts.StepTimeout) as error:
        device.force_stop()
        failed = str(error)
    # nothing of the warm-up is pulled as a later process's
    clear_outputs(device, problems=problems)
    found = {case: code for case, code in skipped().items() if case in selected} if failed else {}
    after = thermal.read(device)
    for case, code in found.items():
        process_log.progress("warm-up", case_failed.failure(case, code, case_failed.SKIPPED).line)
    left_out.update(found)
    counted = COUNTED.search(output)
    if failed and not (found and counted and int(counted.group(2)) == len(found)):
        process_log.coded(f"warmup_failed: {one_line(failed, 300)}; measuring anyway")
        return []
    warmed = [case for case in selected if case not in found]
    if not warmed:
        return None
    heat = thermal.extremes([before], [after], ("before", "after")) or "temperature unavailable"
    process_log.progress("warm-up", f"{len(warmed)} cases x {iterations} samples in {time.monotonic() - started:.0f}s, a pre-flight check, not measured; {heat}")
    return warmed
