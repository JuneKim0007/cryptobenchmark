"""run.resumeBlockRuns: a pass's runs in blocks of k consecutive runs; a block's record, written once its last run closed, lets a rerun of the
same identity keep it (stages/measurement/resume.py)."""
import dataclasses, pathlib

from cryptobench.shared import paths
from cryptobench.shared.digest.tree import file_digest
from cryptobench.shared.document.document import DocumentKind, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.stages.measurement.energy import verdicts
from cryptobench.stages.measurement.session import failed as case_failed

SCHEMA = 4
RECORD_DOC = DocumentKind("block record", SCHEMA)
FINISHED, BOOT_CHANGED = "finished", "boot_changed"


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
    # (a kept run's entry, its absent cases) -> whether they are filled after the missing runs and cells (validation/absent.py)
    later: object = lambda _entry, _cases: False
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
    """{path under the run's folder: sha256} of every file run_paths names."""
    return {path: file_digest(run / path) for path in run_paths(run, pass_folder)}


def run_paths(run, pass_folder):
    """Every file the run's folder holds but OS litter, relative to it; a pass folder that is its only run's leaves its blocks/ out."""
    blocks = paths.Measurement(pass_folder).blocks
    return [path.relative_to(run).as_posix() for path in sorted(run.rglob("*")) if path.is_file() and not path.is_relative_to(blocks) and not paths.litter(path)]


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
                    elif self.blocks.later(run, self.blocks.redo[run["repetition"]]):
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
                    self.remeasured(runs[-1], again)
            write(self.blocks, block, (first, last), runs, (start, self.blocks.boot()))
        for record, run in later:
            self.filled(record, run)

    def filled(self, record, run):
        """A kept run's absent cases measured again and its record rewritten, durably."""
        self.remeasured(run, self.blocks.redo[run["repetition"]])
        rewritten(self.blocks, record)

    def remeasured(self, run, cases):
        """cases measured again in the run's folder, in its order; the run's entry then holds its lines and the redo's, and every failed entry
        but those of the cases measured again. Their failed lines and the energy lines of the cases the redo judged anew are swapped."""
        before = len(self.problems)
        process = self.redo(run["repetition"], cases, tuple(run["failed"]))
        relaunched, failed = ran(process)
        stale = set(case_failed.lines(entry for entry in run["failed"] if entry["case"] in cases)) | replaced(process.judged)
        lines = swapped(run, self.problems, stale, self.problems[before:])
        run.update(self.entry(run["repetition"], lines, run["relaunched"] + relaunched, failed))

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
    """Runs whose energy the end idle reading redid after their record: redone {process folder: the redo's Process.judged}. Each record's
    digests and findings follow the final energy.json; the energy lines of the cases judged anew become the final file's, durably, each
    stale one leaving problems once, so the manifest holds the final verdicts."""
    for record in recorded(blocks.folder).values():
        runs = [run for run in record["processes"] if blocks.folder / run["folder"] in redone]
        for run in runs:
            judged = redone[blocks.folder / run["folder"]]
            final = {case: entry for case, entry in verdicts.cases(paths.Measurement(blocks.folder / run["folder"]).energy).items() if case in judged}
            run["problems"] = swapped(run, problems, replaced(judged), verdicts.case_lines(final))
            run["files"] = run_files(blocks.folder / run["folder"], blocks.folder)
            run["findings"] = blocks.check(run)
        if runs:
            rewritten(blocks, record)


def swapped(run, problems, stale, new):
    """The run's lines without the stale ones, then new; each stale line leaves problems once, its first."""
    for line in stale & set(problems):
        problems.remove(line)
    return [line for line in run["problems"] if line not in stale] + list(new)


def replaced(judged):
    """The energy lines a Process.judged's earlier entries were reported as."""
    return set(verdicts.case_lines({case: entry for case, entry in judged.items() if entry is not None}))


def rewritten(blocks, record):
    """A kept block whose cases a restart launched again: its record replaced, durably, with the runs' new entries."""
    write_text(paths.Measurement(blocks.folder).block(record["block"]), dump_yaml(record), durable=True)
