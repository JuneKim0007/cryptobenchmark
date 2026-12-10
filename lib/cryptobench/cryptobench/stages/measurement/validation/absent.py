"""Absent cells: a planned case of a run with no valid measurement under the current rules table is absent, like one never measured; a rerun
and a run's own end measure them again, the audit lists them. A cell short of any measurement is filled before one a rule marks wrong."""
from cryptobench.shared import paths
from cryptobench.stages.measurement.validation import rules

NEVER_MEASURED = "never_measured"
# the order absent cells are filled and listed in
SHORT, INVALID = 1, 2


def of_run(run, findings):
    """{case: [Finding]} of a checked run in its launch order; None when a fail names no case or one outside order.txt, so the run is
    measured again whole."""
    failed = rules.failed(findings)
    order = run.order or ()
    if any(finding.case is None or finding.case not in order for finding in failed):
        return None
    return {case: [finding for finding in failed if finding.case == case] for case in rules.redone(failed, order)}


def priority(run, case):
    """SHORT for a case the run holds no file of (gave up, missing), INVALID for a measured one a rule marks wrong."""
    return INVALID if paths.Measurement(run.folder).case(case).is_file() and not run.gave_up(case) else SHORT


def run_priority(run, cases):
    return min((priority(run, case) for case in cases), default=INVALID)


def remeasured(unit, pass_folder, expectation):
    """blocks.Blocks.remeasure: a just measured run's cases whose kept file a rule read after its hooks marks wrong (energy, a capped core,
    heat); gave-up and missing cases stay absent for a rerun."""
    def again(entry):
        run = rules.RunFolder(unit, pass_folder / entry["folder"], pass_folder, entry["repetition"], tuple(entry["failed"]), entry["files"])
        found = [rules.Finding(**document) for document in entry["findings"]]
        cases = of_run(run, found) or {}
        return {case: failed for case, failed in cases.items() if priority(run, case) == INVALID}
    return again
