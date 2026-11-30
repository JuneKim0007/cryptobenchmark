import json
import pathlib

import pytest

from cryptobench.shared.stats import descriptive

FIXTURE = json.load(open(pathlib.Path(__file__).with_name("fixture_device_runs.json")))
CALM = descriptive.summarize([100.0, 101.0, 99.0, 100.0, 100.0])
NOISY = descriptive.summarize([100.0] * 47 + [160.0, 170.0, 180.0])
QUARTILES = descriptive.summarize([1, 2, 3, 4])


def jetpack(case):
    """Ours against what Jetpack wrote for a real device case: cov to 12 places, median to 9, and 50 runs."""
    ours, theirs = descriptive.summarize(case["runs"]), case["jetpack"]
    return (round(ours["cov"] - theirs["coefficientOfVariation"], 12), round(ours["median"] - theirs["median"], 9), ours["n"])


def refused(call):
    try:
        call()
    except ValueError:
        return ValueError
    return None


# id, the statistic read, its value
STATISTICS = [
    *((f"jetpack-agrees-{case['case']}", lambda case=case: jetpack(case), (0, 0, 50)) for case in FIXTURE),
    ("quantile-50", lambda: descriptive.quantile([1, 2, 3, 4], 50), 2.5),
    ("quantile-25", lambda: descriptive.quantile([1, 2, 3, 4], 25), 1.75),
    ("quantile-75", lambda: descriptive.quantile([1, 2, 3, 4], 75), 3.25),
    ("one-run-no-spread", lambda: (lambda s: (s["sd"], s["cov"], s["iqr"]))(descriptive.summarize([7.0])), (0.0, 0.0, 0.0)),
    ("qcd-iqr-over-quartile-sum", lambda: round(QUARTILES["qcd"] - (3.25 - 1.75) / (3.25 + 1.75), 7), 0),
    ("calm-cov-within-5", lambda: CALM["cov"] <= 0.05, True),
    ("auto-mean-within-limit", lambda: descriptive.headline(CALM, "auto", 5.0), "mean"),
    ("auto-median-past-limit", lambda: descriptive.headline(CALM, "auto", 0.001), "median"),
    ("noisy-cov-past-5", lambda: NOISY["cov"] > 0.05, True),
    ("auto-outliers-median", lambda: descriptive.headline(NOISY, "auto", 5.0), "median"),
    ("fixed-mean-ignores-cov", lambda: descriptive.headline(descriptive.summarize([1.0, 50.0, 1.0, 60.0]), "mean"), "mean"),
    ("fixed-median", lambda: descriptive.headline(descriptive.summarize([1.0, 1.0, 1.0]), "median"), "median"),
    ("spread-of-mean-is-sd", lambda: descriptive.spread(QUARTILES, "mean"), QUARTILES["sd"]),
    ("spread-of-median-is-iqr", lambda: descriptive.spread(QUARTILES, "median"), QUARTILES["iqr"]),
    ("unknown-mode-refused", lambda: refused(lambda: descriptive.headline(descriptive.summarize([1, 2]), "average")), ValueError),
    ("jetpack-cases-floor", lambda: len(FIXTURE), 2),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in STATISTICS])
def test_statistic(read, value):
    assert read() == value

