"""The chart model's rules on their own: units, defaults, panels, slugs, labels, count metrics."""
import pytest
import yaml

import chart_draw
from cryptobench.stages.analysis.charts import input as chart_input, model as chart_model, report as chart_report
from cryptobench.shared import paths
from cryptobench.shared.settings import defaults
from cryptobench.shared.stats.units import DisplayUnits, number

TIME = [100.0, 101.0, 99.0, 100.0, 100.0] * 10
NO_RUNS = {"id": "a64", "metrics": {"timeNs": {"runs": TIME}, "allocationCount": {"iterations": 1, "runs": []}}}
ALLOC = {"id": "h64", "metrics": {"timeNs": {"runs": TIME}, "allocationCount": {"iterations": 1, "runs": [3.0, 3.0, 3.0, 4.0, 5.0]}}}


def panels(row):
    """The run-level panels a row is drawn on."""
    return [title for title, matches in chart_draw.GROUPS if matches(row)]


def example_at(key):
    document = yaml.safe_load(paths.repo().module_example("config", "config_effective_example.yaml").read_text())["analysis"]
    for step in key.split("."):
        document = document[step]
    return document


# id, the read, its value
UNITS = [
    ("follow-analysis-units", lambda: chart_input.settings({"analysis": {"units": {"latency": "us", "throughput": "ops/s"}}})["units"],
     DisplayUnits("us", "ops/s")),
    ("latency-in-ms", lambda: number(DisplayUnits("ms").latency_of(662)), "0.000662"),
    ("mbs-needs-a-size", lambda: DisplayUnits(throughput="MB/s").throughput_of(100, None), None),
    ("ops-per-second", lambda: DisplayUnits(throughput="ops/s").throughput_of(100, None), 1e7),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in UNITS])
def test_units(read, value):
    assert read() == value


def test_an_unknown_unit_is_refused():
    with pytest.raises(ValueError):
        chart_input.settings({"analysis": {"units": {"latency": "s"}}})


@pytest.mark.parametrize("key", ["charts", "statistic.headline", "statistic.meanUpToCovPercent", "units"])
def test_the_defaults_match_the_config_module_example(key):
    assert defaults.at(f"analysis.{key}") == example_at(key)


# id, the case, the panels it is drawn on
PANELS = [
    *((f"cipher-{a}-by-prepared-group-not-name", {"type": "Cipher", "algorithm": a, "group": g},
       ["Symmetric ciphers"] if g == 1 else []) for a, g in {"ElGamal/NONE/NoPadding": 2, "SM2": 2, "RC5-64/ECB/NoPadding": 1, "ECIES": 2}.items()),
    *((f"no-group-{kind}", {"group": chart_input.UNIDENTIFIED[0], "type": kind}, []) for kind in ("MessageDigest", "Mac", "Cipher")),
    ("hash", {"group": chart_input.HASH[0], "type": "MessageDigest"}, ["Hash / MAC"]),
]


@pytest.mark.parametrize("row, drawn", [pytest.param(*row[1:], id=row[0]) for row in PANELS])
def test_panels(row, drawn):
    assert panels(row) == drawn


# id, the read, its value
NAMES = [
    ("op-slug-underscores", lambda: chart_model.op_slug("GENERATE_KEY_PAIR"), "generate-key-pair"),
    ("op-slug-dashes", lambda: chart_model.op_slug("GENERATE-KEY-PAIR"), "generate-key-pair"),
    ("variant-series-labels", lambda: [chart_draw.label({"algorithm": "SHA-256", "keySize": None, "variant": v}) for v in ("fixed", "notFixed", None)],
     ["SHA-256 fixed", "SHA-256 notFixed", "SHA-256"]),
    ("variant-none-is-empty", lambda: chart_model.variant({}), ""),
    ("summary-header-one-unit-column-no-sd", lambda: [c.strip() for c in chart_report.summary_table([]).splitlines()[0].split("|")][1:-1],
     ["group", "case", "op", "key", "input", "n", "unit", "mean", "median", "q1", "q3", "cov", "qcd", "headline", "flag"]),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in NAMES])
def test_names(read, value):
    assert read() == value


# id, the cases, the count metrics they carry
COUNT_METRICS = [
    ("a-metric-needs-runs", [NO_RUNS, ALLOC], ["allocationCount"]),
    ("none-when-no-case-has-runs", [NO_RUNS], []),
]


@pytest.mark.parametrize("cases, metrics", [pytest.param(*row[1:], id=row[0]) for row in COUNT_METRICS])
def test_count_metrics(cases, metrics):
    assert chart_model.count_metrics(cases) == metrics


def test_a_count_summary_is_none_without_runs():
    assert chart_model.summarize_count(NO_RUNS, {}, "allocationCount") is None
