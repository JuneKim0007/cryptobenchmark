import pytest

import outliers

CLEAN = [100.0, 101.0, 99.0, 100.5, 99.5] * 4
SPREAD = [100.0 + i * 0.001 for i in range(30)] + [100.0 * 1.5 ** i for i in range(1, 30)]
SMALL = [100.0, 101.0, 99.0, 100.0, 102.0, 98.0, 100.0, 101.0, 99.0, 1000.0]


@pytest.mark.parametrize("runs, removed, kept, said", [
    (CLEAN, [], CLEAN, False),
    (CLEAN + [400.0], [400.0], CLEAN, False),
    (SPREAD, [], SPREAD, True),
    (SMALL, [1000.0], SMALL[:-1], False),
], ids=["clean-all-kept", "spike-removed", "over-twenty-removals-keep-every-run", "spike-in-a-small-sample"])
def test_the_outlier_gate(capsys, runs, removed, kept, said):
    got_kept, got_removed = outliers.split(runs, "c1")
    assert got_removed == removed and got_kept == kept
    printed = capsys.readouterr()
    assert ("outliers_kept: c1: more than 20 of" in printed.out + printed.err) == said
