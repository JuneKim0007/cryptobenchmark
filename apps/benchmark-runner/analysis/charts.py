"""IQR bar charts, one per chart group, operation and fixed input size, plus the summary and the data they plot.

    charts.py <benchmark.json> <prepared.yaml> <effective.yaml> <results>

Reads what the run already wrote and draws only what analysis.charts in effective.yaml names (default: all, of
which this file draws iqrBars; analyze.py draws throughput, latency and stability from the same list). Statistics are taken on the measured ns/op,
then shown in analysis.units (default MB/s for payload groups with an input size, ms/op otherwise).

    charts.input  what is read           charts.model  one case, summarised     chart_draw    matplotlib only
    charts.report summary, data, manifest
"""
import pathlib
import sys
from collections import defaultdict

import chart_draw  # noqa: E402
from cryptobench.stages.analysis.charts import input as chart_input, model as chart_model, report as chart_report
from cryptobench.shared import paths
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.tty import answer
from cryptobench.shared.stop.exit_line import ran


def build(benchmark_file, prepared_file, effective_file, results):
    raw, groups, effective = chart_input.load(benchmark_file, prepared_file, effective_file)
    cfg = chart_input.settings(effective)
    cases = [chart_model.summarize_case(c, groups, cfg) for c in raw]
    ungrouped = sum(1 for c in cases if c["group"] == chart_input.UNIDENTIFIED[0])
    if ungrouped:
        process_log.coded(f"chart_group_missing: {ungrouped} of {len(cases)} cases have no chartGroup in {prepared_file}; they are drawn as group 0. "
                          "Run preparation again: groups come from the service type, not from this script.")
    mismatches = chart_report.audit_summary(cases)["mismatches"]
    if mismatches:
        process_log.coded(f"statistics_differ: {len(mismatches)} cases disagree with the statistics androidx reported for the same runs "
                          f"(first: {mismatches[0]}); see auditAgainstJetpack in manifest.yaml")
    root = pathlib.Path(cfg["dir"].replace("<run-id>", cfg["run_id"])) if cfg["dir"] else paths.RunTree(pathlib.Path(results)).charts / cfg["run_id"]
    root.mkdir(parents=True, exist_ok=True)
    written = []
    if "iqrBars" in cfg["charts"]:
        by_chart = defaultdict(list)
        for c in cases:
            by_chart[(c["group"], c["groupLabel"], c["operation"], c["inputSize"])].append(c)
        for (group_id, group_label, operation, size), items in sorted(by_chart.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][3] or 0)):
            written.append(chart_draw.iqr_bars(items, group_label, operation, size, paths.Charts(root).group(group_id, group_label)))
    counts = {m: [r for r in (chart_model.summarize_count(c, groups, m) for c in raw) if r] for m in chart_model.count_metrics(raw)}
    if counts and cfg["countBars"]:
        for metric, rows in counts.items():
            by_chart = defaultdict(list)
            for r in rows:
                by_chart[(r["group"], r["groupLabel"], r["operation"], r["inputSize"])].append(r)
            for (group_id, group_label, operation, size), items in sorted(by_chart.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][3] or 0)):
                written.append(chart_draw.count_bars(items, items[0]["label"], group_label, operation, size, paths.Charts(root).group(group_id, group_label), metric))
    chart_report.write(root, cases, cfg, written, counts)
    return root, written


def main():
    if len(sys.argv) != 5:
        sys.exit("usage: charts.py <benchmark.json> <prepared.yaml> <effective.yaml> <results>")
    root, written = build(*sys.argv[1:5])
    answer(f"charts: {len(written)} written to {root}")


if __name__ == "__main__":
    ran(main)
