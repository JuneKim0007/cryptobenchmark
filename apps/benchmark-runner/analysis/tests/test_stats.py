import json
import pathlib

import pytest
from testkit.compare import Band

from cryptobench.shared.stats import descriptive

FIXTURE = json.load(open(pathlib.Path(__file__).with_name("fixture_device_runs.json")))
CALM = descriptive.summarize([100.0, 101.0, 99.0, 100.0, 100.0])
NOISY = descriptive.summarize([100.0] * 47 + [160.0, 170.0, 180.0])
QUARTILES = descriptive.summarize([1, 2, 3, 4])


def jetpack(case):
    """Ours against what Jetpack wrote for a real device case: cov to 12 places, median to 9, and 50 runs."""
    ours, theirs = descriptive.summarize(case["runs"]), case["jetpack"]
    return (round(ours["cov"] - theirs["coefficientOfVariation"], 12), round(ours["median"] - theirs["median"], 9), ours["n"])


# id, the read of a summary, its value
SUMMARY = [
    *((f"jetpack-agrees-{case['case']}", lambda case=case: jetpack(case), (0, 0, 50)) for case in FIXTURE),
    ("jetpack-cases-floor", lambda: len(FIXTURE), 2),
    ("quantile-50", lambda: descriptive.quantile([1, 2, 3, 4], 50), 2.5),
    ("quantile-25", lambda: descriptive.quantile([1, 2, 3, 4], 25), 1.75),
    ("quantile-75", lambda: descriptive.quantile([1, 2, 3, 4], 75), 3.25),
    ("one-run-no-spread", lambda: (lambda s: (s["sd"], s["cov"], s["iqr"]))(descriptive.summarize([7.0])), (0.0, 0.0, 0.0)),
    ("qcd-iqr-over-quartile-sum", lambda: QUARTILES["qcd"], pytest.approx((3.25 - 1.75) / (3.25 + 1.75), abs=1e-7)),
    ("calm-cov-within-5", lambda: CALM["cov"], Band(hi=0.05)),
    ("noisy-cov-past-5", lambda: NOISY["cov"], Band(lo=0.05 + 1e-12)),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in SUMMARY])
def test_summary(read, value):
    assert read() == value


# id, the summary, the mode, the cov limit (percent), the headline it picks
HEADLINE = [
    ("auto-mean-within-limit", CALM, "auto", 5.0, "mean"),
    ("auto-median-past-limit", CALM, "auto", 0.001, "median"),
    ("auto-outliers-median", NOISY, "auto", 5.0, "median"),
    ("fixed-mean-ignores-cov", descriptive.summarize([1.0, 50.0, 1.0, 60.0]), "mean", None, "mean"),
    ("fixed-median", descriptive.summarize([1.0, 1.0, 1.0]), "median", None, "median"),
]


@pytest.mark.parametrize("summary, mode, limit, headline", [pytest.param(*row[1:], id=row[0]) for row in HEADLINE])
def test_headline(summary, mode, limit, headline):
    assert descriptive.headline(summary, mode, *([limit] if limit is not None else [])) == headline


def test_an_unknown_headline_mode_is_refused():
    with pytest.raises(ValueError):
        descriptive.headline(descriptive.summarize([1, 2]), "average")


@pytest.mark.parametrize("mode, field", [("mean", "sd"), ("median", "iqr")], ids=["of-mean-is-sd", "of-median-is-iqr"])
def test_spread(mode, field):
    assert descriptive.spread(QUARTILES, mode) == QUARTILES[field]
