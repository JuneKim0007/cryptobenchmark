import math
import random
from functools import cache

import pytest

from cryptobench.shared.stats import inference
from testkit.compare import Band

EXACT, NORMAL = inference.EXACT, inference.NORMAL_APPROX


def draws(rng, kind, n):
    return [rng.gauss(0, 1) if kind == "normal" else rng.expovariate(1.0) for _ in range(n)]


def shapiro_rates():
    rng = random.Random(1)
    normal = sum(inference.shapiro_wilk(draws(rng, "normal", 36))[1] < inference.ALPHA for _ in range(400)) / 400
    skewed = sum(inference.shapiro_wilk(draws(rng, "exponential", 36))[1] < inference.ALPHA for _ in range(200)) / 200
    return normal, skewed


def qq_pass_rate(draw):
    def passes(seed):
        rng = random.Random(seed)
        return inference.qq_test([draw(rng) for _ in range(50)])[2]
    return sum(passes(seed) for seed in range(200)) / 200


@cache
def shifted():
    rng = random.Random(2)
    return [rng.gauss(100, 1) for _ in range(36)]


@cache
def ratio_sides():
    rng = random.Random(3)
    base = [rng.gauss(1000, 10) for _ in range(36)]
    return base, [v * 1.3 for v in base]


@cache
def ramp_and_flat():
    rng = random.Random(4)
    ramp = [100 * (1 + 0.3 * i / 99) + rng.gauss(0, 0.5) for i in range(100)]
    return ramp, [rng.gauss(100, 1) for _ in range(100)]


def ratio(seed=None):
    base, other = ratio_sides()
    return inference.ratio_of_medians(base, other, resamples=2000, **({} if seed is None else {"seed": seed}))


SEVEN = [1.0, 2.0, 4.0, 3.0, 9.0, 5.0, 6.0]
BIG = inference.EXACT_MAX + 1


def below(hi):
    return Band(hi=hi)


def above(lo):
    return Band(lo=lo)


# id, the read, its value (a Band: a rate or score inside its bounds)
NORMALITY = [
    ("shapiro-rejects-normal-at-about-alpha-skewed-almost-always", shapiro_rates, (Band(0.02, 0.09), Band(0.9, 1.0))),
    ("shapiro-none-without-spread", lambda: inference.shapiro_wilk([5.0] * 10), None),
    ("shapiro-none-with-too-few", lambda: inference.shapiro_wilk([1.0, 2.0]), None),
    ("qq-score-one-on-a-line", lambda: inference.qq_score([3 + 2 * z for z in inference.normal_scores(40)]), pytest.approx(1, abs=1e-12)),
    ("qq-score-skewed-below-0.8", lambda: inference.qq_score([2.0 ** i for i in range(40)]), below(0.8)),
    ("qq-critical-50-nist-ppcc", lambda: inference.qq_critical(50), pytest.approx(0.9761, abs=0.002)),
    ("qq-critical-rises-with-n", lambda: sorted([inference.qq_critical(n) for n in (50, 20, 100)]),
     [inference.qq_critical(20), inference.qq_critical(50), inference.qq_critical(100)]),
    ("qq-normal-50-passes-most-seeds", lambda: qq_pass_rate(lambda rng: rng.gauss(0, 1)), above(0.9)),
    ("qq-lognormal-50-fails-most-seeds", lambda: qq_pass_rate(lambda rng: rng.lognormvariate(0, 1)), below(0.1)),
    ("qq-below-eight-no-verdict", lambda: inference.qq_test(SEVEN), None),
    ("qq-eight-has-a-verdict", lambda: inference.qq_test(SEVEN + [7.0]) is None, False),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in NORMALITY])
def test_normality(read, value):
    assert read() == value


# id, the read, its value: Mann-Whitney (U, p, method) and Cliff's delta (delta, label)
TWO_SAMPLE = [
    ("mw-tells-a-shift", lambda: inference.mann_whitney(shifted(), [v + 5 for v in shifted()])[1], below(1e-6)),
    ("mw-copy-not-told", lambda: inference.mann_whitney(shifted(), list(shifted())), (36 * 36 / 2, 1.0, NORMAL)),
    ("mw-exact-3", lambda: inference.mann_whitney([1, 2, 3], [4, 5, 6]), (0.0, 2 / 20, EXACT)),
    ("mw-exact-8", lambda: inference.mann_whitney(list(range(8)), list(range(8, 16)))[1:], (2 / 12870, EXACT)),
    ("mw-exact-interleaved", lambda: inference.mann_whitney([1, 3, 5, 7], [2, 4, 6, 8]), (6.0, 2 * 24 / 70, EXACT)),
    ("mw-exact-counts-sum", lambda: sum(inference._u_counts(inference.EXACT_MAX, inference.EXACT_MAX)),
     math.comb(2 * inference.EXACT_MAX, inference.EXACT_MAX)),
    ("mw-ties-normal", lambda: inference.mann_whitney([1, 2, 2], [3, 4, 5])[2], NORMAL),
    ("mw-large-normal", lambda: inference.mann_whitney(list(range(BIG)), list(range(BIG, 2 * BIG)))[2], NORMAL),
    ("cliffs-up", lambda: inference.cliffs_delta([1, 2, 3], [4, 5, 6]), (1.0, "large")),
    ("cliffs-down", lambda: inference.cliffs_delta([4, 5, 6], [1, 2, 3]), (-1.0, "large")),
    ("cliffs-same", lambda: inference.cliffs_delta([1, 2, 3], [1, 2, 3]), (0.0, "negligible")),
    ("cliffs-romano-labels", lambda: [inference.cliffs_delta([0] * 1000, [1] * k + [0] * (1000 - k))[1] for k in (146, 200, 400, 500)],
     ["negligible", "small", "medium", "large"]),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in TWO_SAMPLE])
def test_two_sample(read, value):
    assert read() == value


# id, the read, its value: the ratio of medians (ratio, low, high)
INTERVAL = [
    ("holds-a-known-ratio", lambda: (lambda r, lo, hi: (r, lo < 1.3 < hi))(*ratio()), (pytest.approx(1.3, abs=1e-12), True)),
    ("repeats-under-its-seed", ratio, ratio()),
    ("another-seed-differs", lambda: ratio(seed=9) == ratio(), False),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in INTERVAL])
def test_interval(read, value):
    assert read() == value


# id, the series, its drift (ratio, p, method)
DRIFT = [
    ("ramp", lambda: ramp_and_flat()[0], (above(1.15), below(1e-6), NORMAL)),
    ("flat", lambda: ramp_and_flat()[1], (pytest.approx(1, abs=0.01), Band(0, 1), NORMAL)),
    ("too-short-none", lambda: [1.0] * 5, None),
    ("thirds-under-eight-no-p", lambda: [100.0 + i for i in range(23)], (above(1), None, None)),
    ("thirds-of-eight-exact", lambda: [100.0 + i for i in range(24)], (above(1), 2 / 12870, EXACT)),
]


@pytest.mark.parametrize("series, value", [pytest.param(*row[1:], id=row[0]) for row in DRIFT])
def test_drift(series, value):
    found = inference.drift(series())
    assert (found if found is None else tuple(found)) == value
