"""The analysis scripts over a measured benchmark.json, each a subprocess by path and each on its own; a failed one is its own charts_failed line."""
import os, sys, time

from cryptobench.pipeline.took import elapsed
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.stdout import WROTE
from cryptobench.shared import paths
from cryptobench.shared.device import timeouts
from cryptobench.shared.document.document import read_json
from cryptobench.shared.errors.line import one_line
from cryptobench.shared.log.flags import captured


def analyse(results, files, effective, preparation, benchmark, written, repetitions):
    process_log.data(WROTE, paths.Measurement(benchmark).json)
    files["benchmark"] = paths.Measurement(benchmark).json
    if repetitions > 1:
        files["processes"] = written
    started = time.monotonic()
    data, prepared = str(paths.Measurement(benchmark).json), str(paths.Preparation(preparation).prepared)
    # charts only show a benchmark already paid for: a failure is noted, the others still run, and the run keeps its files
    analysis = str(paths.RunTree(results).analysis.root)
    processes = list(map(str, written if repetitions > 1 else [data]))
    cases = len(read_json(data, missing={}).get("benchmarks") or [])
    process_log.coded(f"analysis_started: {cases} cases from {data}, {len(processes)} processes")
    failures, runs = [], (("analysis/analyze.py", data, analysis, str(effective), prepared), ("analysis/run_counts.py", analysis, *processes),
                          ("analysis/credibility.py", analysis, *processes), ("analysis/charts.py", data, prepared, str(effective), str(results)))
    for script, *arguments in runs:
        if failed := drawing_failed(script, *arguments):
            process_log.coded(f"charts_failed: {failed}")
            failures.append(script)
    process_log.coded(f"analysis_ended: {len(runs) - len(failures)} of {len(runs)} scripts ok" + (f"; failed: {', '.join(failures)}" if failures else "") + f"; wrote {analysis}")
    elapsed("analyse", started)


def drawing_failed(script, *arguments):
    """The reason this analysis script failed, else None; each line it printed joins the log."""
    try:
        done = timeouts.run("analysis", [sys.executable, str(paths.repo().runner / script), *arguments], capture_output=True, text=True, check=False,
                            env=captured(dict(os.environ)))
    except timeouts.StepTimeout as error:
        return one_line(error)
    process_log.adopt(done.stdout + done.stderr)
    if done.returncode == 0:
        return None
    last = done.stderr.strip().splitlines()[-1:] or [f"exit {done.returncode}"]
    return one_line(f"{script}: {last[0]}")
