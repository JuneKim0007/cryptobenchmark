"""run.resumeBlockRuns: a pass's runs in blocks of k consecutive runs; a block's record, written once its last run closed, lets a rerun of the
same identity keep it (stages/measurement/resume.py)."""
import dataclasses, pathlib

from cryptobench.shared import paths
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.document.document import DocumentKind, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.log.crypto_log import coded_parts, process_log
from cryptobench.stages.measurement.session.failed import Failure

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
    # repetition -> {case: [Finding]}: a kept run's absent cases the restart launches again (resume.RedoPlan)
    redo: dict
    label: str | None = None
    boot: object = lambda: None
    # the redo repetitions holding only cells a rule marks wrong: filled after the missing runs and cells (validation/absent.py)
    later: frozenset = frozenset()
    # a just measured run's entry -> {case: [Finding]}: its kept cases a rule read after its hooks marks wrong, measured again at once
    remeasure: object = lambda _entry: {}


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
    absent cases go through redo(repetition, findings, its recorded failed entries) and whose record entry is then rewritten; any other block
    is measured run by run, each run's lines being what measure(repetition) added to problems, then recorded. A run whose kept cases
    blocks.remeasure names goes through redo once more before its record. Missing runs and cells come first, then runs only a rule marks wrong."""
    Measured(blocks, folder, redo, problems).each(measure, keep)


@dataclasses.dataclass(frozen=True)
class Measured:
    """One pass's runs being measured: folder(repetition) is a run's folder, redo the relaunch of a run's cases (None on a host)."""
    blocks: Blocks
    folder: object
    redo: object
    problems: list

    def each(self, measure, keep):
        kept, later = recorded(self.blocks.folder), []
        for block, first, last in ranges(self.blocks.repetitions, self.blocks.size):
            if block in kept:
                for run in kept[block]["processes"]:
                    self.problems.extend(run["problems"])
                    if run["repetition"] not in self.blocks.redo:
                        keep(run["repetition"])
                    elif run["repetition"] in self.blocks.later:
                        later.append((kept[block], run))
                    else:
                        self.filled(kept[block], run)
                continue
            start, runs = self.blocks.boot(), []
            for repetition in range(first, last + 1):
                before = len(self.problems)
                relaunched, failed = ran(measure(repetition))
                runs.append(self.entry(repetition, self.problems[before:], relaunched, failed))
                again = self.blocks.remeasure(runs[-1]) if self.redo else {}
                if again:
                    self.remeasured(runs[-1], again, self.problems[before:])
            write(self.blocks, block, (first, last), runs, (start, self.blocks.boot()))
        for record, run in later:
            self.filled(record, run)

    def filled(self, record, run):
        """A kept run's absent cases measured again and its record rewritten, durably."""
        self.remeasured(run, self.blocks.redo[run["repetition"]], run["problems"])
        rewritten(self.blocks, record)

    def remeasured(self, run, cases, lines):
        """cases measured again in the run's folder, in its order; the run's entry then holds lines and the redo's, and every failed entry but
        those of the cases measured again, whose failed and energy lines leave it and problems once."""
        stale = {Failure(entry["case"], entry["code"], entry["class"], entry["detail"]).line for entry in run["failed"] if entry["case"] in cases}
        stale |= set(energy_lines(lines, lambda case: case in cases))
        for line in stale & set(self.problems):
            self.problems.remove(line)
        before = len(self.problems)
        relaunched, failed = ran(self.redo(run["repetition"], cases, tuple(run["failed"])))
        kept = [line for line in lines if line not in stale]
        run.update(self.entry(run["repetition"], kept + self.problems[before:], run["relaunched"] + relaunched, failed))

    def entry(self, repetition, lines, relaunched, failed):
        """A run's record entry with its check_run findings."""
        into = self.folder(repetition)
        entry = {"repetition": repetition, "folder": into.relative_to(self.blocks.folder).as_posix(), "problems": list(lines),
                 "relaunched": list(relaunched), "failed": list(failed), "files": run_files(into, self.blocks.folder)}
        return entry | {"findings": self.blocks.check(entry)}


def ran(process):
    """A measured process's relaunches and failed entries; a host run's (None) has neither."""
    return (list(process.relaunched), list(process.failed)) if process is not None else ([], [])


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
    """Runs whose energy the end idle reading redid after their record: redone {process folder: (the redo's energy lines, the cases an earlier
    run's entry stands for)}. Each record's digests and findings follow the final energy.json; the energy lines of every other case become the
    redo's, durably, each stale one leaving problems once, so the manifest holds the final verdicts."""
    for record in recorded(blocks.folder).values():
        runs = [run for run in record["processes"] if blocks.folder / run["folder"] in redone]
        for run in runs:
            lines, kept = redone[blocks.folder / run["folder"]]
            stale = energy_lines(run["problems"], lambda case: case not in kept)
            run["problems"] = [line for line in run["problems"] if line not in stale] + lines
            run["files"] = run_files(blocks.folder / run["folder"], blocks.folder)
            run["findings"] = blocks.check(run)
            for line in stale:
                if line in problems:
                    problems.remove(line)
        if runs:
            rewritten(blocks, record)


def energy_lines(lines, of):
    """The energy lines of the cases of(case) holds; energy.py's report_cases writes `<code>: <case>: <detail>`."""
    return [line for line in lines if line.startswith(ENERGY_LINES) and of(coded_parts(line)[1].split(": ", 1)[0])]


def rewritten(blocks, record):
    """A kept block whose cases a restart launched again: its record replaced, durably, with the runs' new entries."""
    write_text(paths.Measurement(blocks.folder).block(record["block"]), dump_yaml(record), durable=True)
