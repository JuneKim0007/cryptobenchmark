import math
import random
from functools import cache

import pytest

from cryptobench.shared.stats import inference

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

# id (behaviour-first), the read, its value; a rate band over seeds reads True when inside its band
READS = [
    ("normality-shapiro-rejects-normal-at-about-alpha-skewed-almost-always",
     lambda: (lambda n, s: 0.02 <= n <= 0.09 and s > 0.9)(*shapiro_rates()), True),
    ("normality-shapiro-none-without-spread", lambda: inference.shapiro_wilk([5.0] * 10), None),
    ("normality-shapiro-none-with-too-few", lambda: inference.shapiro_wilk([1.0, 2.0]), None),
    ("normality-qq-score-one-on-a-line", lambda: abs(inference.qq_score([3 + 2 * z for z in inference.normal_scores(40)]) - 1) < 1e-12, True),
    ("normality-qq-score-skewed-below-0.8", lambda: inference.qq_score([2.0 ** i for i in range(40)]) < 0.8, True),
    ("normality-qq-critical-50-nist-ppcc", lambda: abs(inference.qq_critical(50) - 0.9761) < 0.002, True),
    ("normality-qq-critical-rises-with-n", lambda: inference.qq_critical(20) < inference.qq_critical(50) < inference.qq_critical(100), True),
    ("normality-qq-normal-50-passes-most-seeds", lambda: qq_pass_rate(lambda rng: rng.gauss(0, 1)) >= 0.9, True),
    ("normality-qq-lognormal-50-fails-most-seeds", lambda: qq_pass_rate(lambda rng: rng.lognormvariate(0, 1)) <= 0.1, True),
    ("normality-qq-below-eight-no-verdict", lambda: inference.qq_test(SEVEN), None),
    ("normality-qq-eight-has-a-verdict", lambda: inference.qq_test(SEVEN + [7.0]) is not None, True),
    ("two-sample-mw-tells-a-shift", lambda: inference.mann_whitney(shifted(), [v + 5 for v in shifted()])[1] < 1e-6, True),
    ("two-sample-mw-copy-not-told", lambda: inference.mann_whitney(shifted(), list(shifted())), (36 * 36 / 2, 1.0, NORMAL)),
    ("two-sample-mw-exact-3", lambda: inference.mann_whitney([1, 2, 3], [4, 5, 6]), (0.0, 2 / 20, EXACT)),
    ("two-sample-mw-exact-8", lambda: inference.mann_whitney(list(range(8)), list(range(8, 16)))[1:], (2 / 12870, EXACT)),
    ("two-sample-mw-exact-interleaved", lambda: inference.mann_whitney([1, 3, 5, 7], [2, 4, 6, 8]), (6.0, 2 * 24 / 70, EXACT)),
    ("two-sample-mw-exact-counts-sum", lambda: sum(inference._u_counts(inference.EXACT_MAX, inference.EXACT_MAX)),
     math.comb(2 * inference.EXACT_MAX, inference.EXACT_MAX)),
    ("two-sample-mw-ties-normal", lambda: inference.mann_whitney([1, 2, 2], [3, 4, 5])[2], NORMAL),
    ("two-sample-mw-large-normal", lambda: inference.mann_whitney(list(range(BIG)), list(range(BIG, 2 * BIG)))[2], NORMAL),
    ("two-sample-cliffs-up", lambda: inference.cliffs_delta([1, 2, 3], [4, 5, 6]), (1.0, "large")),
    ("two-sample-cliffs-down", lambda: inference.cliffs_delta([4, 5, 6], [1, 2, 3]), (-1.0, "large")),
    ("two-sample-cliffs-same", lambda: inference.cliffs_delta([1, 2, 3], [1, 2, 3]), (0.0, "negligible")),
    ("two-sample-cliffs-romano-labels",
     lambda: [inference.cliffs_delta([0] * 1000, [1] * k + [0] * (1000 - k))[1] for k in (146, 200, 400, 500)],
     ["negligible", "small", "medium", "large"]),
    ("interval-ratio-holds-a-known-ratio", lambda: (lambda r, lo, hi: abs(r - 1.3) < 1e-12 and lo < 1.3 < hi)(*ratio()), True),
    ("interval-ratio-repeats-under-its-seed", lambda: ratio() == ratio(), True),
    ("interval-ratio-another-seed-differs", lambda: ratio(seed=9) != ratio(), True),
    ("drift-ramp", lambda: (lambda r, p, m: (r > 1.15, p < 1e-6, m))(*inference.drift(ramp_and_flat()[0])), (True, True, NORMAL)),
    ("drift-flat", lambda: abs(inference.drift(ramp_and_flat()[1])[0] - 1) < 0.01, True),
    ("drift-too-short-none", lambda: inference.drift([1.0] * 5), None),
    ("drift-thirds-under-eight-no-p", lambda: (lambda r, p, m: (r > 1, p, m))(*inference.drift([100.0 + i for i in range(23)])), (True, None, None)),
    ("drift-thirds-of-eight-exact", lambda: inference.drift([100.0 + i for i in range(24)])[1:], (2 / 12870, EXACT)),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in READS])
def test_inference(read, value):
    assert read() == value
