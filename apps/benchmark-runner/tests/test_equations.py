"""The interval of the median and its half-width, each rule on its own."""
import math

from cryptobench.shared.stats.equations import half_width, median_ranks, rank_interval


def test_the_ranks_are_the_widest_binomial_tail_within_the_level():
    for n in range(6, 120):
        low, high, coverage = median_ranks(n)
        tail = lambda r: sum(math.comb(n, k) for k in range(r)) / 2 ** n
        assert high == n + 1 - low and coverage == 1 - 2 * tail(low)
        assert tail(low) <= 0.025 < tail(low + 1) and coverage >= 0.95


def test_the_ranks_match_the_published_values():
    assert median_ranks(36)[:2] == (12, 25)
    assert median_ranks(50)[:2] == (18, 33)


def test_the_rank_interval_reads_the_values_at_those_ranks():
    low, high, _ = median_ranks(9)
    assert rank_interval(list(range(1, 10))) == (low, 5, high)


def test_the_interval_stays_inside_the_data_when_n_is_small():
    assert rank_interval([2.0, 4.0]) == (2.0, 3.0, 4.0)


def test_a_split_distribution_gets_a_wide_interval():
    assert half_width([1000.0] * 12 + [1300.0] * 12) > 0.1

