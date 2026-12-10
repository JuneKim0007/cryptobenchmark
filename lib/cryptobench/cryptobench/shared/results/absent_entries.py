"""A unit's manifest absent: entries, {pass, run, case, code, reruns}: the cells a run that reached its end left absent, each with the
same-identity reruns that measured it again and still found it absent; read back by the next rerun and the audit; the run_incomplete line."""
from cryptobench.shared import paths
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.results import skipped

ABSENT = "absent"
# the name the single pass is counted and audited under
SINGLE = "single"


def key(entry):
    return entry["pass"], entry["run"], entry["case"]


def read(unit):
    """The unit's absent: entries; () for a manifest without, or none."""
    return tuple(read_yaml(paths.RunTree(unit).manifest, missing={}).get(ABSENT) or ())


def complete(unit):
    """A run that reached its end with no cell absent: finished (paths.finished) and its manifest lists no absent: entry."""
    return paths.finished(unit) and not read(unit)


def reruns(entries):
    """{(pass, run, case): reruns} of absent: entries."""
    return {key(entry): entry["reruns"] for entry in entries}


def counted(cells, earlier):
    """cells ({pass, run, case, code}, resume.unfilled) with reruns: one more than earlier's entry of the cell, earlier the entries a
    same-identity rerun read at its publish; 0 for a cell earlier does not list."""
    before = reruns(earlier)
    return [{**cell, "reruns": before[key(cell)] + 1 if key(cell) in before else 0} for cell in cells]


def listed(cells, earlier):
    """The absent: entries of a run that reached its end, and its run_incomplete line when there are any."""
    entries = counted(cells, earlier)
    if entries:
        by_pass = skipped.counts(entry["pass"] or SINGLE for entry in entries)
        again = [entry["reruns"] for entry in entries if entry["reruns"]]
        process_log.coded(f"run_incomplete: {len(entries)} absent cell{'s' if len(entries) != 1 else ''} ({by_pass}), listed in "
                          f"{paths.MANIFEST} {ABSENT}; a rerun with the same identity measures them"
                          + (f"; {len(again)} still absent after earlier reruns, up to {max(again)}" if again else ""))
    return entries
