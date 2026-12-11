"""A rerun of a stopped run, or of one whose manifest lists absent cells, keeps the blocks it finished when its identity is the same, checks
every kept run under the current rules and launches its absent cases again (RedoPlan, validation/absent.py); any other rerun starts fresh."""
import dataclasses, itertools, pathlib

from cryptobench.shared import paths
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.results import absent_entries, run_record
from cryptobench.shared.settings.effective_view import RunView
from cryptobench.stages.measurement.session import blocks, variant_order
from cryptobench.stages.measurement.session.measure import process_folder
from cryptobench.stages.measurement.session.failed import SKIPPED
from cryptobench.stages.measurement.validation import absent, expectation, rules
from cryptobench.shared.log.crypto_log import process_log

BLOCK_UNVERIFIED = "block_unverified"


@dataclasses.dataclass(frozen=True)
class RedoPlan:
    """kept: the paths a publish leaves in place; cases: (pass, repetition) -> {case: [Finding]}, the absent cases of a kept run, launched
    again in it; findings: run -> [Finding], every kept run's content check; absent: the earlier manifest's absent: entries, the reruns each
    cell already took."""
    kept: tuple = ()
    cases: dict = dataclasses.field(default_factory=dict)
    findings: dict = dataclasses.field(default_factory=dict)
    absent: tuple = ()

    def of_pass(self, label):
        return {repetition: failed for (name, repetition), failed in self.cases.items() if name == label}


NOTHING = RedoPlan()


def record(effective, capture, options):
    """The run's record (shared/results/run_record.py) with the order its seed chooses."""
    order = variant_order.chosen(RunView(read_yaml(effective)).order_seed)[1]
    return run_record.of(effective, capture, order, options)


def planned(effective, capture, target, options):
    """At the publish of a measuring run: per pass the leading blocks whose records verify and whose runs pass check_run or fail only by
    case, their run folders, records and preparation/ beside them; printed before anything runs. A finished unit resumes only for the
    absent cells its manifest lists."""
    if absent_entries.complete(target):
        return NOTHING
    found = records(target)
    if not found:
        return NOTHING
    now = record(effective, capture, options)
    earlier = next((record["identity"] for _, _, record in found if isinstance(record, dict) and isinstance(record.get("identity"), dict)), None)
    changed = run_record.changed(earlier, now) if earlier is not None else ["schema"]
    if changed:
        process_log.coded(f"identity_changed: {', '.join(changed)}; starting fresh")
        return NOTHING
    keep, cases, findings, order = [], {}, {}, list(now["run"].get("passes") or {})
    size = RunView(read_yaml(effective)).resume_block_runs
    for folder in sorted(dict.fromkeys(folder for folder, _, _ in found), key=lambda folder: order.index(folder.name) if folder.name in order else -1):
        keep += leading(target, folder, [(path, record) for at, path, record in found if at == folder], now, (cases, findings), size)
    # the plan the kept runs were converted with; a newly measured process pulls its own over it
    plan = paths.RunTree(target).preparation.root
    redo = RedoPlan(tuple(keep + ([relative(target, plan)] if keep and plan.is_dir() else [])), cases, findings, absent_entries.read(target))
    for (label, repetition), failed in cases.items():
        process_log.progress("redo", f"{label + ' pass: ' if label else ''}run {repetition}: "
                             + ", ".join(f"{case} ({found[0].code})" for case, found in failed.items()))
    return redo


def records(target):
    """(pass folder, record path, record or the reason it could not be read) for every record under benchmark/."""
    benchmark = paths.RunTree(target).benchmark.root
    found = []
    for folder in sorted({path.parent.parent for path in benchmark.rglob(paths.BLOCK_PATTERN) if path.parent.name == paths.BLOCKS}):
        for path in paths.Measurement(folder).block_records():
            try:
                found.append((folder, path, read_yaml(path)))
            except Exception as error:
                found.append((folder, path, f"unreadable: {type(error).__name__}"))
    return found


def leading(target, folder, found, now, checked, size):
    """The kept paths of one pass (kept_records), each block's runs and record; its block_unverified and resumed: lines."""
    records, stopped = kept_records(target, folder, found, now, checked)
    if stopped:
        process_log.coded(f"{BLOCK_UNVERIFIED}: {stopped[0]}: {stopped[1]}; it and every later block of this pass are measured again")
    kept = []
    for path, record in records:
        kept += [relative(target, folder / run["folder"]) for run in record["processes"]] + [relative(target, path)]
    if records:
        resumed(records[-1][1], size)
    return kept


def kept_records(target, folder, found, now, checked):
    """The (path, record)s of blocks 1..m in order a rerun keeps, each verified and its runs checked; the (path, reason) of the first block after
    them that fails, or None. checked: (cases, findings) a kept run's absent cases and check findings join."""
    by_block = {block_of(path): (path, record) for path, record in found}
    kept = []
    for block in itertools.count(1):
        if block not in by_block:
            return kept, None
        path, record = by_block[block]
        reason = unverified(record, block, now) or sized(record, kept[-1][1] if kept else None) or content(target, folder, record, *checked)
        if reason:
            return kept, (path, reason)
        kept.append((path, record))


def absent_cells(unit, folder, found):
    """(run, case, code) of every cell a same-identity rerun of the pass measures again (kept_records against block 1's identity): a block
    never recorded, or one a rerun cannot keep, with every block after it, holds every planned case absent; cells short of a measurement
    come first, then measured ones a rule marks wrong, each in run order and that run's own order.txt."""
    first = first_record(found)
    cases, recorded = {}, {block_of(path) for path, _ in found}
    records, _ = kept_records(unit, folder, found, first["identity"], (cases, {}))
    runs = {entry["repetition"]: rules.RunFolder.recorded(unit, folder, entry) for _, record in records for entry in record["processes"]}
    whole, kept = {}, {record["block"] for _, record in records}
    for block, start, end in blocks.ranges(first["repetitions"], first["size"]):
        if block not in kept:
            whole.update(dict.fromkeys(range(start, end + 1), absent.NEVER_MEASURED if block not in recorded else BLOCK_UNVERIFIED))
    skipped = {entry["case"] for run in runs.values() for entry in run.failed if entry["class"] == SKIPPED}
    # a pass no run of which was kept plans prepared.yaml's cases; without a readable one, a run not kept plans its own order.txt
    plan = expectation.of(first["identity"]["run"], first["pass"]).planned(paths.RunTree(unit).preparation.prepared)
    planned = [case for case in dict.fromkeys(case for run in runs.values() for case in run.order or ()) if case not in skipped] or (
        None if plan.unread else list(plan.cases))
    order = {repetition: rules.RunFolder(unit, process_folder(folder, repetition, first["repetitions"]), folder, repetition).order
             for repetition in whole} | {repetition: run.order for repetition, run in runs.items()}
    cells = [(absent.SHORT, repetition, case, code) for repetition, code in whole.items()
             for case in (planned if planned is not None else unplanned(plan, repetition, order[repetition], skipped))]
    for (_, repetition), found_cases in cases.items():
        cells += [(absent.priority(runs[repetition], case), repetition, case, failed[0].code) for case, failed in found_cases.items()]
    rank = {repetition: {case: at for at, case in enumerate(order[repetition] or planned or ())} for repetition in order}
    return [(repetition, case, code) for _, repetition, case, code in
            sorted(cells, key=lambda cell: (cell[0], cell[1], rank[cell[1]].get(cell[2], len(rank[cell[1]]))))]


def unplanned(plan, repetition, order, skipped):
    """A run's cases when prepared.yaml cannot be read: its own order.txt; with none either, the plan's read error, never an empty plan."""
    if order is None:
        raise InputError(f"{plan.unread}; run {repetition} has no {paths.ORDER}, so its planned cases are unknown")
    return [case for case in order if case not in skipped]


def passes(target):
    """{pass folder: [(record path, record)]} of every pass under benchmark/ holding a readable record."""
    by_pass = {}
    for folder, path, record in records(target):
        by_pass.setdefault(folder, []).append((path, record))
    return {folder: found for folder, found in by_pass.items() if any(isinstance(record, dict) for _, record in found)}


def unfilled(target):
    """[{pass, run, case, code}] every absent cell of the unit, the ones a same-identity rerun measures again."""
    return [{"pass": label(found), "run": run, "case": case, "code": code} for folder, found in passes(target).items()
            for run, case, code in absent_cells(target, folder, found)]


def first_record(found):
    """The first readable record of a pass's (path, record)s: its identity, pass, repetitions and size are every block's."""
    return next(record for _, record in found if isinstance(record, dict))


def label(found):
    return first_record(found)["pass"]


def content(target, folder, record, cases, findings):
    """check_run of every run of a verified record against its own run block; why the block cannot be kept, or None. A run failing only by
    case keeps the block with those absent cases to launch again, in an energy run too: each case's window is its own; a fail of a whole-run
    file does not."""
    want = expectation.of(record["identity"]["run"], record["pass"])
    again = {}
    for run in record["processes"]:
        checked = rules.RunFolder.recorded(target, folder, run)
        found = rules.check_run(checked, want)
        findings[checked.run] = found
        failed = rules.failed(found)
        if not failed:
            continue
        absent_cases = absent.of_run(checked, found)
        if absent_cases is None:
            return f"{run['folder']}: {failed[0].code}: {failed[0].detail}"
        again[(record["pass"], run["repetition"])] = absent_cases
    cases.update(again)
    return None


def block_of(path):
    return int(path.stem.rpartition("-")[2]) if path.stem.rpartition("-")[2].isdigit() else 0


def relative(target, path):
    return pathlib.PurePosixPath(path.relative_to(target).as_posix())


def unverified(record, block, now):
    """Why a record cannot be kept, or None."""
    if isinstance(record, str):
        return record
    try:
        if not blocks.RECORD_DOC.accepts(record.get("schemaVersion")):
            return blocks.refused(record)
        changed = run_record.changed(record["identity"], now)
        if changed:
            return f"identity differs from this run's: {', '.join(changed)}"
        if record["outcome"] != blocks.FINISHED:
            return f"outcome {record['outcome']}"
        span = blocks.ranges(record["repetitions"], record["size"])
        if block > len(span) or (record["block"], record["runs"]["first"], record["runs"]["last"]) != span[block - 1]:
            return "its runs are not the block's"
        if [run["repetition"] for run in record["processes"]] != list(range(record["runs"]["first"], record["runs"]["last"] + 1)):
            return "its processes are not the block's runs"
        if any(not {"problems", "relaunched", "failed", "files"} <= set(run) for run in record["processes"]):
            return "a process entry lacks problems, relaunched, failed or files"
    except (KeyError, TypeError, AttributeError) as error:
        return f"malformed: {type(error).__name__}: {error}"
    return None


def sized(record, last):
    """Every kept block of a pass shares block 1's size, the size the pass resumes in (blocks.size)."""
    return f"its size {record['size']} differs from block 1's {last['size']}" if last and record["size"] != last["size"] else None


def span(first, last):
    return f"{first}" if first == last else f"{first}-{last}"


def resumed(last, configured):
    label, blocks_kept, runs, total = last["pass"], last["block"], last["runs"]["last"], last["repetitions"]
    then = f"restarting at run {runs + 1}" if runs < total else "every run of it measured"
    size = f"; blocks of {last['size']} runs as recorded, not run.resumeBlockRuns {configured}" if last["size"] != configured else ""
    process_log.coded(f"resumed: {label + ' pass: ' if label else ''}kept block{'s' if blocks_kept > 1 else ''} {span(1, blocks_kept)} "
                      f"(run{'s' if runs > 1 else ''} {span(1, runs)}), {then}{size}")


def note(target):
    """The manifest's resumed: per pass the blocks a publish kept and the runIds that measured them; read before this run records any."""
    kept = {}
    for _, _, record in records(target):
        if isinstance(record, dict):
            kept.setdefault(record.get("pass"), []).append(record)
    return [{"pass": label, "blocks": span(min(r["block"] for r in done), max(r["block"] for r in done)),
             "runs": span(min(r["runs"]["first"] for r in done), max(r["runs"]["last"] for r in done)),
             "runIds": sorted({r.get("runId") for r in done}, key=str)} for label, done in kept.items()]
