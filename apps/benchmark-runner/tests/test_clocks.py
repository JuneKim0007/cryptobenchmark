"""The CPU clocks reading: a lock is floor equal to ceiling on every online core, a raised floor is not one, an unreadable core is unknown;
a lock released mid-run reads "false"; a core below its hardware maximum is capped."""
import pytest

from cryptobench.shared.device import clocks

SCALING = "cpu0 1 sched_pixel 422000 2246000 2246000\ncpu7 1 sched_pixel 533000 3782000 3782000\n"
PINNED = "cpu0 1 performance 2246000 2246000 2246000\ncpu1 0 - - - -\n"
CAPPED = "cpu0 1 sched_pixel 422000 2246000 2246000\ncpu7 1 sched_pixel 533000 3398000 3782000\ncpu6 0 - - - -\n"


@pytest.mark.parametrize("reading, value", [
    (lambda _f: clocks.locked([clocks.parse(SCALING)]), False),
    (lambda _f: clocks.locked([clocks.parse(PINNED), clocks.parse(PINNED)]), True),
    (lambda _f: clocks.locked([clocks.parse("cpu0 1 - - - -\n")]), None),
    (lambda folder: clocks.runtime_locked([clocks.write(folder / "clocks.yaml", clocks.parse(PINNED), clocks.parse(SCALING))]), "false"),
    (lambda _f: clocks.parse("cpu[0-9]* 1 - - - -\n"), []),
    (lambda _f: {k: clocks.parse(SCALING)[1][k] for k in ("index", "cpuMaxKhz")}, {"index": 7, "cpuMaxKhz": 3782000}),
    (lambda _f: clocks.capped(clocks.parse(CAPPED)), {"cpu7": 3398000}),
    (lambda _f: clocks.capped(clocks.parse(SCALING)), {}),
], ids=["raised-floor-not-a-lock", "pinned-every-core-is-a-lock", "unreadable-is-unknown", "released-mid-run-is-false", "no-cpu-directory-no-cores",
        "core-index-and-max", "below-hardware-max-capped-offline-not", "at-hardware-max-not-capped"])
def test_clock_reading(reading, value, tmp_path):
    assert reading(tmp_path) == value
