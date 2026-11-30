"""The start margin after a sequence of run outcomes, and the start limit it gives."""
import pytest

from cryptobench.stages.measurement.start_margin import (
    CLEAN, HOT, IGNORED, StartMargin, StartMarginRule, first_margin, next_margin, start_limit,
)

RULE = StartMarginRule(initial=0.25, factor=2, maximum=3.0, clean_runs=10, recovery=0.05)
FIRST = first_margin(RULE)


@pytest.mark.parametrize("start, outcomes, margin", [
    *[(FIRST, [HOT] * n, StartMargin(celsius)) for n, celsius in ((1, 0.5), (2, 1.0), (3, 2.0), (4, 3.0), (5, 3.0))],
    (StartMargin(1.0, clean_streak=9), [HOT], StartMargin(2.0, clean_streak=0)),
    (StartMargin(1.0), [CLEAN] * 9, StartMargin(1.0, clean_streak=9)),
    (StartMargin(1.0), [CLEAN] * 10, StartMargin(0.95)),
    (FIRST, [CLEAN] * 500, StartMargin(0.25)),
    (StartMargin(1.0, clean_streak=4), [IGNORED], StartMargin(1.0, clean_streak=4)),
    (FIRST, [HOT, HOT, *[CLEAN] * 10, HOT, *[CLEAN] * 20], StartMargin(1.8)),
], ids=[*(f"{n}-hot-doubles-up-to-the-maximum" for n in range(1, 6)), "a-hot-run-ends-a-clean-streak", "nine-clean-keep-it",
        "ten-clean-narrow-by-the-recovery", "never-below-the-initial", "ignored-changes-nothing", "a-replayed-session-settles-and-recovers"])
def test_next_margin(start, outcomes, margin):
    for outcome in outcomes:
        start = next_margin(start, outcome, RULE)
    assert start == margin


def test_the_first_limit_is_the_kept_temperature_less_the_initial_margin_and_never_reaches_it():
    assert start_limit(36.0, FIRST) == 35.75 < 36.0
