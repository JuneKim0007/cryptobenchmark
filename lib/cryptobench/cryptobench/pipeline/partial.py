"""A run that stopped before its end, or ended with absent cells: its manifest marked partial, with the case runs each process folder holds."""
import contextlib

from cryptobench.shared import paths
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.results import skipped


def done(benchmark):
    """{process folder: case files} under benchmark/, the cases measured and the case runs behind them."""
    folders = {p.parent.relative_to(benchmark).as_posix() or ".": sorted(f.stem for f in p.glob("*.json") if not paths.litter(f)) for p in sorted(benchmark.rglob(paths.CASES)) if p.is_dir()}
    return {"caseRuns": sum(len(cases) for cases in folders.values()), "cases": len({c for cases in folders.values() for c in cases}),
            "processes": {folder: len(cases) for folder, cases in folders.items()}}


def absent(results, cells):
    """The partial record of a run that reached its end with absent cells ({pass, run, case, code}, resume.unfilled), None without."""
    if not cells:
        return None
    by_pass = skipped.counts(cell["pass"] or "single" for cell in cells)
    process_log.coded(f"run_incomplete: {len(cells)} absent cell{'s' if len(cells) != 1 else ''} ({by_pass}), "
                      f"listed in {paths.MANIFEST} partial.absent; a rerun with the same identity measures them")
    return {"reason": "absent", **done(paths.RunTree(results).benchmark.root), "absent": list(cells)}


def reason(error):
    return "interrupted" if isinstance(error, KeyboardInterrupt) else f"{type(error).__name__}: {one_line(error)}"


@contextlib.contextmanager
def kept(results, write):
    """write(partial, pulled) records the manifest of a measure that raised; the error still ends the run, a failed write only warns."""
    try:
        yield
    except BaseException as error:
        tree = paths.RunTree(results)
        record = {"reason": reason(error), **done(tree.benchmark.root)}
        prepared = tree.preparation
        try:
            write(record, {key: path for key, path in (("prepared", prepared.prepared), ("skipped", prepared.skipped)) if path.is_file()})
        except Exception as failed:
            process_log.coded(f"partial_manifest_failed: {type(failed).__name__}: {one_line(failed)}")
        raise
