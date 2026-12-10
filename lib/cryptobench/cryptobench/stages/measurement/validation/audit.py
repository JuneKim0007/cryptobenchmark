"""pipeline.py --audit: a campaign's results read, never changed: per unit, pass and case the runs present, relaunches, rejected attempts,
findings and the runs whose median sits outside the case's spread across runs (flagged only), and the absent cells a rerun would measure
again with the valid runs each case still needs, into <results>/audit.yaml; a unit holding a block record of another schema is refused by
its line, the others audited, and the audit then ends unsupported_schema_version."""
import collections, pathlib, statistics

from cryptobench.shared import paths
from cryptobench.shared.document.document import DocumentKind, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.stdout import WROTE
from cryptobench.shared.results import absent_entries
from cryptobench.shared.stats.descriptive import summarize
from cryptobench.stages.measurement import resume
from cryptobench.stages.measurement.session import blocks
from cryptobench.stages.measurement.validation import expectation, rules

AUDIT_DOC = DocumentKind("audit", 1)
# Tukey's fences over the runs' medians; fewer runs give no spread to stand outside of
FENCE, SPREAD_RUNS = 1.5, 4
ASIDE = {paths.SUPERSEDED, paths.REJECTED}


def units(root):
    """Every measured unit under root: a folder holding manifest.yaml and benchmark/, outside superseded/ and rejected/."""
    return [manifest.parent for manifest in sorted(root.rglob(paths.MANIFEST))
            if not ASIDE.intersection(manifest.relative_to(root).parts) and paths.RunTree(manifest.parent).benchmark.root.is_dir()]


def rejected(unit):
    """(pass, case) -> rejected attempts, from rejected/*/**/why.yaml."""
    counted = collections.Counter()
    for why in sorted(paths.RunTree(unit).rejected.rglob(paths.WHY)):
        document = read_yaml(why)
        run = pathlib.PurePosixPath(document["run"])
        counted[(run.parent.name or None, document["case"])] += 1
    return counted


def outliers(medians):
    """{run: median} -> the runs outside the fences, when there are enough runs to have a spread."""
    if len(medians) < SPREAD_RUNS:
        return []
    summary = summarize(list(medians.values()))
    low, high = summary["q1"] - FENCE * summary["iqr"], summary["q3"] + FENCE * summary["iqr"]
    return sorted(run for run, median in medians.items() if not low <= median <= high)


def audited_pass(unit, folder, found, attempts, listed):
    """One pass of one unit, found its (record path, record)s: per case what its kept runs hold; its absent cells as a rerun finds them
    (resume.absent_cells), each with the reruns listed, the manifest's absent: entries, count for it."""
    cases = collections.defaultdict(lambda: {"runsPresent": 0, "relaunched": 0, "rejected": 0, "findings": collections.Counter(), "medians": {}})
    records = [record for _, record in found if isinstance(record, dict)]
    label, runs = records[0]["pass"], 0
    for record in records:
        want = expectation.of(record["identity"]["run"], record["pass"])
        for entry in record["processes"]:
            runs += 1
            run = rules.RunFolder.recorded(unit, folder, entry)
            for finding in rules.check_run(run, want):
                if finding.case:
                    cases[finding.case]["findings"][finding.code] += 1
            for case in run.order or ():
                result = run.result(case)
                if result.path.is_file():
                    cases[case]["runsPresent"] += 1
                    if not isinstance(result.benchmarks, str):
                        cases[case]["medians"][run.run] = statistics.median(result.benchmarks[0]["metrics"]["timeNs"]["runs"])
            for relaunch in entry.get("relaunched") or []:
                cases[relaunch["case"]]["relaunched"] += 1
    for (name, case), count in attempts.items():
        if name == label:
            cases[case]["rejected"] += count
    taken = absent_entries.reruns(listed)
    cells = [{"run": run, "case": case, "code": code, "reruns": taken.get((label, run, case), 0)} for run, case, code in resume.absent_cells(unit, folder, found)]
    return {"runs": runs, "cases": {case: {"runsPresent": found["runsPresent"], "relaunched": found["relaunched"], "rejected": found["rejected"],
                                           "findings": dict(sorted(found["findings"].items())), "outliers": outliers(found["medians"])}
                                    for case, found in sorted(cases.items())},
            "absent": cells,
            "needed": dict(sorted(collections.Counter(cell["case"] for cell in cells).items()))}


def printed(name, document):
    """One absent line per cell and one needed line per pass, in the order a rerun fills them."""
    for label, audited in document.items():
        for cell in audited["absent"]:
            again = f", still absent after {cell['reruns']} rerun{'s' if cell['reruns'] != 1 else ''}" if cell["reruns"] else ""
            process_log.progress("absent", f"{name} {label}: run {cell['run']}: {cell['case']} ({cell['code']}{again})")
        if audited["needed"]:
            process_log.progress("needed", f"{name} {label}: {sum(audited['needed'].values())} runs: "
                                 + ", ".join(f"{case} {count}" for case, count in audited["needed"].items()))


def audit(root):
    """The audit document of every unit under root; reads only."""
    document = {"schemaVersion": AUDIT_DOC.version, "units": {}}
    for unit in units(root):
        name = unit.relative_to(root).as_posix() or "."
        other = next(((path, record) for _folder, path, record in resume.records(unit)
                      if isinstance(record, dict) and not blocks.RECORD_DOC.accepts(record.get("schemaVersion"))), None)
        if other:
            document["units"][name] = {"refused": blocks.refused(other[1], str(other[0]))}
            continue
        attempts, listed = rejected(unit), absent_entries.read(unit)
        document["units"][name] = {
            (resume.label(found) or absent_entries.SINGLE): audited_pass(unit, folder, found, attempts, listed) for folder, found in resume.passes(unit).items()}
        printed(name, document["units"][name])
    return document


def written(root):
    """audit.yaml at root, the only file the audit writes, and its wrote: line; then each refused unit's line and unsupported_schema_version."""
    root = pathlib.Path(root)
    document = audit(root)
    path = write_text(root / paths.AUDIT, dump_yaml(document))
    process_log.data(WROTE, path)
    refused = [unit["refused"] for unit in document["units"].values() if "refused" in unit]
    for line in refused:
        process_log.coded(line)
    if refused:
        raise InputError(f"unsupported_schema_version: {len(refused)} of {len(document['units'])} units refused, the others audited in {path}")
    return path
