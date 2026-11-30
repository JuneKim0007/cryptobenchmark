"""The chart model's rules on their own: units, defaults, panels, slugs, labels, count metrics."""
import pytest
import yaml

import chart_draw
import chart_input
import chart_model
import chart_report
from cryptobench.shared import paths
from cryptobench.shared.settings import defaults
from cryptobench.shared.stats.units import DisplayUnits, number

TIME = [100.0, 101.0, 99.0, 100.0, 100.0] * 10
NO_RUNS = {"id": "a64", "metrics": {"timeNs": {"runs": TIME}, "allocationCount": {"iterations": 1, "runs": []}}}
ALLOC = {"id": "h64", "metrics": {"timeNs": {"runs": TIME}, "allocationCount": {"iterations": 1, "runs": [3.0, 3.0, 3.0, 4.0, 5.0]}}}
PANELS = {"ElGamal/NONE/NoPadding": 2, "SM2": 2, "RC5-64/ECB/NoPadding": 1, "ECIES": 2}


def refused(call):
    try:
        call()
    except ValueError:
        return ValueError
    return None


def example_defaults():
    analysis = yaml.safe_load(paths.repo().module_example("config", "config_effective_example.yaml").read_text())["analysis"]
    keys = ("charts", "statistic.headline", "statistic.meanUpToCovPercent", "units")
    return [(key, defaults.at(f"analysis.{key}") == _at(analysis, key)) for key in keys]


def _at(document, key):
    for step in key.split("."):
        document = document[step]
    return document


def header():
    line = chart_report.summary_table([]).splitlines()[0]
    return ("| unit | mean | median | q1 | q3 | cov |" in line, "sd (ns)" in line)


# id, the read, its value
RULES = [
    ("units-follow-analysis-units", lambda: chart_input.settings({"analysis": {"units": {"latency": "us", "throughput": "ops/s"}}})["units"],
     DisplayUnits("us", "ops/s")),
    ("units-latency-in-ms", lambda: number(DisplayUnits("ms").latency_of(662)), "0.000662"),
    ("units-mbs-needs-a-size", lambda: DisplayUnits(throughput="MB/s").throughput_of(100, None), None),
    ("units-ops-per-second", lambda: DisplayUnits(throughput="ops/s").throughput_of(100, None), 1e7),
    ("units-unknown-refused", lambda: refused(lambda: chart_input.settings({"analysis": {"units": {"latency": "s"}}})), ValueError),
    ("defaults-match-the-config-module-example", example_defaults,
     [("charts", True), ("statistic.headline", True), ("statistic.meanUpToCovPercent", True), ("units", True)]),
    ("cipher-panel-by-prepared-group-not-name",
     lambda: [a for a, g in PANELS.items() if chart_draw.is_symmetric_cipher({"type": "Cipher", "algorithm": a, "group": g})],
     ["RC5-64/ECB/NoPadding"]),
    ("op-slug-underscores", lambda: chart_model.op_slug("GENERATE_KEY_PAIR"), "generate-key-pair"),
    ("op-slug-dashes", lambda: chart_model.op_slug("GENERATE-KEY-PAIR"), "generate-key-pair"),
    ("summary-one-unit-per-row", header, (True, False)),
    ("no-group-on-no-group-panel",
     lambda: [any(matches({"group": chart_input.UNIDENTIFIED[0], "type": kind}) for _, matches in chart_draw.GROUPS)
              for kind in ("MessageDigest", "Mac", "Cipher")], [False, False, False]),
    ("hash-on-the-hash-panel", lambda: chart_draw.GROUPS[1][1]({"group": chart_input.HASH[0], "type": "MessageDigest"}), True),
    ("variant-series-labels", lambda: [chart_draw.label({"algorithm": "SHA-256", "keySize": None, "variant": v}) for v in ("fixed", "notFixed", None)],
     ["SHA-256 fixed", "SHA-256 notFixed", "SHA-256"]),
    ("variant-none-is-empty", lambda: chart_model.variant({}), ""),
    ("count-metric-needs-runs", lambda: chart_model.count_metrics([NO_RUNS, ALLOC]), ["allocationCount"]),
    ("count-summary-none-without-runs", lambda: chart_model.summarize_count(NO_RUNS, {}, "allocationCount"), None),
    ("count-metric-none-when-no-case-has-runs", lambda: chart_model.count_metrics([NO_RUNS]), []),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in RULES])
def test_chart_rule(read, value):
    assert read() == value
