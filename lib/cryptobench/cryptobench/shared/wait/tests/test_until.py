"""until() on a fake clock: checks first, returns at the first accepted value, stops at the deadline, sleeps min(every, left)."""
import pytest

from cryptobench.shared.wait.until import until
from testkit.fakes.clock import FakeClock


def counting(values):
    def check(_clock):
        seen = iter(values)
        return lambda: next(seen)
    return check


def slow(clock):
    def check():
        clock.now += 4
    return check


@pytest.mark.parametrize("check, accept, every, bound, waited, slept", [
    (lambda _clock: lambda: "device", lambda v: v == "device", 10, 60, ("device", 0.0, True), []),
    (counting([1, 2, 3, 4]), lambda v: v >= 3, 10, 60, (3, 20.0, True), [10, 10]),
    (counting(range(100)), lambda _v: False, 10, 25, (3, 25.0, False), [10, 10, 5]),
    (lambda _clock: lambda: None, lambda v: v is not None, 1, 0, (None, 0.0, False), []),
    (slow, lambda v: v is not None, 10, 12, (None, 16.0, False), [8]),
], ids=["already-true-no-sleep", "first-accepted", "deadline-returns-last-unmet", "zero-bound-checks-once", "slow-check-shortens-the-sleep"])
def test_until(check, accept, every, bound, waited, slept):
    clock = FakeClock()
    assert tuple(until(check(clock), accept, every, bound, clock)) == waited and clock.slept == slept
