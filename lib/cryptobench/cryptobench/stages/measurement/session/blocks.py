"""run.resumeBlockRuns: a pass's runs in blocks of k consecutive runs; a block's record, written once its last run closed, lets a rerun of the
same identity keep it (stages/measurement/resume.py)."""
import dataclasses, pathlib

from cryptobench.shared import paths
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.document.document import DocumentKind, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.log.crypto_log import process_log

SCHEMA = 4
RECORD_DOC = DocumentKind("block record", SCHEMA)
FINISHED, BOOT_CHANGED = "finished", "boot_changed"
# the per-case verdict lines of energy.py's report_cases, which the end idle reading's energy again words anew
ENERGY_LINES = ("energy_case_invalid: ", "energy_case_flagged: ")


@dataclasses.dataclass(frozen=True)
class Blocks:
    """One pass's runs: folder is the pass's folder, label its name (None for the single pass); boot() reads the device's boot id, None on a host;
    run_id is effective.yaml's runId, which a record names as the run that measured it."""
    folder: pathlib.Path
    size: int
    repetitions: int
    identity: dict
    run_id: str | None
    # a recorded run's entry -> its check_run findings as documents (validation/report.py checker)
    check: object
    # repetition -> {case: [Finding]}: a kept run's cases the restart launches again (resume.RedoPlan)
    redo: dict
    label: str | None = None
    boot: object = lambda: None


def ranges(repetitions, size):
    """(block, first run, last run), blocks numbered from 1; the last block may be shorter."""
    return [(block, first, min(first + size - 1, repetitions)) for block, first in enumerate(range(1, repetitions + 1, size), 1)]


def size(folder, configured):
    """The size the pass folder's kept records were measured in, so a changed run.resumeBlockRuns resumes their blocks; configured when none."""
    return next((record["size"] for record in recorded(folder).values()), configured)


def refused(record, where="block record"):
    """Why a record of another schema is never read: no reader or shim for it; the freeze that wrote it can audit it."""
    return f"unsupported_schema_version: {where}: {record.get('schemaVersion')}, this build reads {SCHEMA}; audit it from its freeze"


def where(folder, label, block):
    return f"{label + ' pass ' if label else ''}block {block} ({paths.Measurement(folder).block(block)})"


def recorded(folder):
    """{block: record} of the pass folder's records; after a publish only the blocks the rerun keeps are left."""
    return {record["block"]: record for record in map(read_yaml, paths.Measurement(folder).block_records())}


def run_files(run, pass_folder):
    """{path under the run's folder: sha256} of every file it holds but OS litter; a pass folder that is its only run's leaves its blocks/ out."""
    blocks = paths.Measurement(pass_folder).blocks
    return {path.relative_to(run).as_posix(): file_digest(path) for path in sorted(run.rglob("*"))
            if path.is_file() and not path.is_relative_to(blocks) and not paths.litter(path)}


def measured(blocks, folder, measure, keep, redo, problems):
    """A recorded block's runs go through keep(repetition), their recorded problem lines joining problems, but a run blocks.redo names, whose
    cases go through redo(repetition, findings, its recorded failed entries) and whose record entry is then rewritten; any other block is measured
    run by run, each run's lines being what measure(repetition) added to problems, its relaunches and failures the process it returns (None: none),
    then recorded."""
    kept = recorded(blocks.folder)
    for block, first, last in ranges(blocks.repetitions, blocks.size):
        if block in kept:
            for run in kept[block]["processes"]:
                before = len(problems)
                problems += run["problems"]
                if run["repetition"] not in blocks.redo:
                    keep(run["repetition"])
                    continue
                process = redo(run["repetition"], blocks.redo[run["repetition"]], tuple(run["failed"]))
                relaunched, failed = ran(process)
                run.update(run_entry(blocks, folder, run["repetition"], problems[before:], run["relaunched"] + relaunched, run["failed"] + failed))
                run["findings"] = blocks.check(run)
            if any(run["repetition"] in blocks.redo for run in kept[block]["processes"]):
                rewritten(blocks, kept[block])
            continue
        start, runs = blocks.boot(), []
        for repetition in range(first, last + 1):
            before = len(problems)
            relaunched, failed = ran(measure(repetition))
            runs.append(run_entry(blocks, folder, repetition, problems[before:], relaunched, failed))
        for run in runs:
            run["findings"] = blocks.check(run)
        write(blocks, block, (first, last), runs, (start, blocks.boot()))


def ran(process):
    """A measured process's relaunches and failed entries; a host run's (None) has neither."""
    return (list(process.relaunched), [failure.record for failure in process.failures]) if process is not None else ([], [])


def run_entry(blocks, folder, repetition, lines, relaunched, failed):
    into = folder(repetition)
    return {"repetition": repetition, "folder": into.relative_to(blocks.folder).as_posix(), "problems": list(lines), "relaunched": list(relaunched),
            "failed": list(failed), "files": run_files(into, blocks.folder)}


def write(blocks, block, span, runs, boot):
    """Durable and exclusive: a stop before it leaves the block unfinished, and this write never replaces a record (rewritten() does)."""
    outcome = FINISHED if boot[0] == boot[1] else BOOT_CHANGED
    if outcome == BOOT_CHANGED:
        process_log.coded(f"boot_changed: {where(blocks.folder, blocks.label, block)}: the device restarted during runs {span[0]}-{span[1]}; "
                          "a rerun measures them again")
    record = {"schemaVersion": SCHEMA, "pass": blocks.label, "block": block, "runs": {"first": span[0], "last": span[1]},
              "repetitions": blocks.repetitions, "size": blocks.size, "identity": blocks.identity, "runId": blocks.run_id, "bootId": {"start": boot[0], "end": boot[1]},
              "outcome": outcome, "processes": runs}
    path = paths.Measurement(blocks.folder).block(block)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, dump_yaml(record), durable=True, exclusive=True)


def refreshed(blocks, redone, problems):
    """Runs whose energy the end idle reading redid after their record: redone {process folder: the redo's energy lines}. Each record's
    digests follow and its energy lines become the redo's, durably; each stale line leaves problems once, so the manifest holds the final verdicts."""
    for record in recorded(blocks.folder).values():
        runs = [run for run in record["processes"] if blocks.folder / run["folder"] in redone]
        for run in runs:
            stale = [line for line in run["problems"] if line.startswith(ENERGY_LINES)]
            run["problems"] = [line for line in run["problems"] if not line.startswith(ENERGY_LINES)] + redone[blocks.folder / run["folder"]]
            run["files"] = run_files(blocks.folder / run["folder"], blocks.folder)
            for line in stale:
                if line in problems:
                    problems.remove(line)
        if runs:
            rewritten(blocks, record)


def rewritten(blocks, record):
    """A kept block whose cases a restart launched again: its record replaced, durably, with the runs' new entries."""
    write_text(paths.Measurement(blocks.folder).block(record["block"]), dump_yaml(record), durable=True)
