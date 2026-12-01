import pytest

from perfrepair.dto.dossier import Estimate
from perfrepair.result.gain import (IMPROVED, UNCHANGED, WORSE, by_change, change_of, label_of, noise_of, option_label,
                                    strict_passes)


def e(metric, ratio, p, n=50):
    return Estimate(metric, ratio, p, n, "OP key 128 input 64 WARM")


@pytest.mark.parametrize("ratio,p,want", [
    (0.8, 0.99, IMPROVED), (1.2, 0.01, WORSE), (0.8, 0.9, UNCHANGED), (1.2, 0.1, UNCHANGED), (0.99, 0.99, UNCHANGED),
    (1.02, 0.01, UNCHANGED), (0.5, None, UNCHANGED), (None, 0.99, UNCHANGED)])
def test_a_change_is_beyond_both_noise_and_the_improving_ratio(ratio, p, want):
    assert change_of(ratio, p) == want


@pytest.mark.parametrize("p, noise", [(0.99, "beyond"), (0.01, "beyond"), (0.5, "within"), (None, "unknown")])
def test_noise_says_whether_the_bootstrap_tells_the_sides_apart(p, noise):
    assert noise_of(p) == noise


TRADE_OFF = (e("timeNs", 0.7, 0.99), e("allocationCount", 1.5, 0.01))


# id, an option's estimates -> its label, the metrics improved and worse, whether the strict rule passes
@pytest.mark.parametrize("estimates, read", [
    pytest.param(TRADE_OFF, ("trade_off", ["timeNs"], ["allocationCount"], False), id="one-metric-up-and-one-down-is-a-trade-off"),
    pytest.param((e("timeNs", 0.7, 0.99), e("energyJ", 1.0, None, 1)), ("improves", ["timeNs"], [], True), id="improves"),
    pytest.param((e("timeNs", 1.3, 0.01),), ("worse", [], ["timeNs"], False), id="worse"),
    pytest.param((e("timeNs", 1.0, 0.5),), ("unchanged", [], [], False), id="unchanged"),
    pytest.param((), ("not_measured", [], [], False), id="not-measured"),
    pytest.param((e("energyJ", 0.8, None, 1),), ("unchanged", [], [], True), id="the-strict-rule-reads-the-ratio-only-as-the-verdict-does"),
])
def test_label(estimates, read):
    assert (option_label(estimates), by_change(estimates, IMPROVED), by_change(estimates, WORSE), strict_passes(estimates)) == read


def test_no_estimate_labels_as_an_empty_list():
    assert label_of([]) == option_label(()) == "not_measured"
