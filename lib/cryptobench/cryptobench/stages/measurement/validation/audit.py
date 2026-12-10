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
from cryptobench.shared.stats.descriptive import summarize
from cryptobench.stages.measurement import resume
from cryptobench.stages.measurement.session import blocks
from cryptobench.stages.measurement.session.failed import SKIPPED
from cryptobench.stages.measurement.validation import absent, expectation, rules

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


def audited_pass(unit, folder, records, attempts):
    """One pass of one unit: per case what its kept runs hold."""
    cases = collections.defaultdict(lambda: {"runsPresent": 0, "relaunched": 0, "rejected": 0, "findings": collections.Counter(), "medians": {}})
    label, runs = records[0]["pass"], 0
    for record in records:
        want = expectation.of(record["identity"]["run"], record["pass"])
        for entry in record["processes"]:
            runs += 1
            run = rules.RunFolder(unit, folder / entry["folder"], folder, entry["repetition"], tuple(entry["failed"]), entry["files"])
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
    cells = absent_cells(unit, folder, records)
    return {"runs": runs, "cases": {case: {"runsPresent": found["runsPresent"], "relaunched": found["relaunched"], "rejected": found["rejected"],
                                           "findings": dict(sorted(found["findings"].items())), "outliers": outliers(found["medians"])}
                                    for case, found in sorted(cases.items())},
            "absent": [{"run": run, "case": case, "code": code} for run, case, code in cells],
            "needed": dict(sorted(collections.Counter(case for _, case, _ in cells).items()))}


def absent_cells(unit, folder, records):
    """(run, case, code) of every cell a rerun of the pass measures again, by its own rules (resume.unverified and resume.content): a block
    never recorded, or one a rerun cannot keep, with every block after it, holds every planned case absent; cells short of a measurement come
    first, then measured ones a rule marks wrong, each in run and order.txt order."""
    first, by_block = records[0], {record.get("block"): record for record in records}
    cases, findings, later, runs, whole, kept = {}, {}, set(), {}, {}, True
    for block, start, end in blocks.ranges(first["repetitions"], first["size"]):
        record = by_block.get(block)
        kept = kept and record is not None and not (resume.unverified(record, block, record["identity"])
                                                    or resume.content(unit, folder, record, cases, findings, later))
        if not kept:
            whole.update(dict.fromkeys(range(start, end + 1), absent.NEVER_MEASURED if record is None else "block_unverified"))
            continue
        for entry in record["processes"]:
            runs[entry["repetition"]] = rules.RunFolder(unit, folder / entry["folder"], folder, entry["repetition"], tuple(entry["failed"]), entry["files"])
    skipped = {entry["case"] for run in runs.values() for entry in run.failed if entry["class"] == SKIPPED}
    planned = [case for case in dict.fromkeys(case for run in runs.values() for case in run.order or ()) if case not in skipped] or prepared(unit)
    cells = [(absent.SHORT, repetition, case, code) for repetition, code in whole.items() for case in planned]
    for (_, repetition), found in cases.items():
        cells += [(absent.priority(runs[repetition], case), repetition, case, failed[0].code) for case, failed in found.items()]
    rank = {case: at for at, case in enumerate(planned)}
    return [(repetition, case, code) for _, repetition, case, code in sorted(cells, key=lambda cell: (cell[0], cell[1], rank.get(cell[2], len(rank))))]


def prepared(unit):
    """The cases of the unit's prepared.yaml: the plan of a pass no run of which was kept."""
    return [case["id"] for case in read_yaml(paths.RunTree(unit).preparation.prepared, missing={}).get("cases") or []]


def printed(name, document):
    """One absent line per cell and one needed line per pass, in the order a rerun fills them."""
    for label, audited in document.items():
        for cell in audited["absent"]:
            process_log.progress("absent", f"{name} {label}: run {cell['run']}: {cell['case']} ({cell['code']})")
        if audited["needed"]:
            process_log.progress("needed", f"{name} {label}: {sum(audited['needed'].values())} runs: "
                                 + ", ".join(f"{case} {count}" for case, count in audited["needed"].items()))


def audit(root):
    """The audit document of every unit under root; reads only."""
    document = {"schemaVersion": AUDIT_DOC.version, "units": {}}
    for unit in units(root):
        by_pass, name = collections.defaultdict(list), unit.relative_to(root).as_posix() or "."
        found = [(folder, path, record) for folder, path, record in resume.records(unit) if isinstance(record, dict)]
        other = next(((path, record) for _folder, path, record in found if not blocks.RECORD_DOC.accepts(record.get("schemaVersion"))), None)
        if other:
            document["units"][name] = {"refused": blocks.refused(other[1], str(other[0]))}
            continue
        for folder, _path, record in found:
            by_pass[folder].append(record)
        attempts = rejected(unit)
        document["units"][name] = {
            (records[0]["pass"] or "single"): audited_pass(unit, folder, records, attempts) for folder, records in by_pass.items()}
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
