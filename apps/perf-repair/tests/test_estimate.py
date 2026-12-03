import json
import random
import statistics
from dataclasses import replace

import pytest
from helpers import summary
from testkit.compare import Band

from cryptobench.shared.stats import bootstrap
from cryptobench.shared.stats.bootstrap import median_interval
from perfrepair.data_handler.inbound.results import read_results
from perfrepair.result.estimate import compare, p_improve

RNG = random.Random(7)


def process(level_, n=50, sd=0.5):
    return tuple(level_ + RNG.gauss(0, sd) for _ in range(n))


BEFORE = (process(100), process(112), process(90))
AFTER = (process(98), process(110), process(88))


def flat(processes):
    return (tuple(v for p in processes for v in p),)


SAME = process(100)


# id, the before and after processes -> the probability the after side is better (None: too few runs)
@pytest.mark.parametrize("before, after, p", [
    pytest.param((process(100),), (process(50),), Band(0.99 + 1e-9, 1), id="a-clear-win-is-near-certain"),
    pytest.param((SAME,), (SAME,), Band(0.45, 0.55), id="identical-data-is-a-coin-flip"),
    pytest.param(((100.0,),), (process(50),), None, id="fewer-than-two-runs-give-none"),
    pytest.param(((100.0, 100.0),), ((100.0, 100.0),), 0.5, id="equal-runs-are-a-tie-each-resample"),
])
def test_p_improve(before, after, p):
    assert p_improve(before, after) == p


# id, the before and after summaries and the metric's orientation -> the comparison (ratio, pImprove, n, reason)
@pytest.mark.parametrize("before, after, lower, expected", [
    pytest.param(summary(100, n=1), summary(50), True, (0.5, None, 1, None), id="one-run-gives-a-ratio-and-no-probability"),
    pytest.param(summary(0), summary(5), True, (None, 0.0, 50, "zero_median: the before median is 0"), id="zero-median"),
    pytest.param(replace(summary(100), kind="measured"), replace(summary(50), kind="estimated"), True,
                 (None, None, 0, "energy_kinds_differ: measured before, estimated after"), id="energy-kinds-differ"),
    pytest.param(summary(100), summary(200), False, (0.5, Band(0.99 + 1e-9, 1), 50, None), id="higher-is-better"),
])
def test_compare(before, after, lower, expected):
    c = compare(before, after, lower_is_better=lower)
    assert (c.ratio, c.pImprove, c.n, c.reason) == expected


def test_resampling_by_process_widens_what_concatenated_runs_hide():
    by_process, concatenated = p_improve(BEFORE, AFTER), p_improve(flat(BEFORE), flat(AFTER))
    assert by_process < concatenated - 0.1 and by_process < 0.8


SEEDS = range(1, 6)


def test_a_small_win_is_likely_under_every_seed_and_seeds_agree_closely():
    ps = [p_improve(BEFORE, AFTER, seed=s) for s in SEEDS]
    assert all(0.5 < p < 1 for p in ps)
    assert max(ps) - min(ps) < 0.06 and len(set(ps)) > 1


@pytest.mark.parametrize("seed", SEEDS)
def test_the_interval_spans_the_processes_and_holds_the_pooled_median(monkeypatch, seed):
    monkeypatch.setattr(bootstrap, "SEED", seed)
    medians = sorted(statistics.median(p) for p in BEFORE)
    pooled = statistics.median(flat(BEFORE)[0])
    low, high = median_interval(BEFORE)
    assert min(flat(BEFORE)[0]) <= low < pooled < high <= max(flat(BEFORE)[0])
    assert low < (medians[0] + pooled) / 2 and high > (medians[-1] + pooled) / 2


# id, the processes -> the pooled median's interval (None, None: too few runs)
@pytest.mark.parametrize("processes, interval", [
    pytest.param(((5.0,),), (None, None), id="one-run-has-none"),
    pytest.param((tuple(float(v) for v in range(1, 51)),), (11.0, 40.0), id="one-process-spans-its-median"),
])
def test_median_interval(processes, interval):
    assert median_interval(processes) == interval


def _case(runs):
    return {"id": "c", "type": "T", "algorithm": "A", "provider": "P", "operation": "OP",
            "metrics": {"timeNs": {"runs": runs}}}


# id, the per-process files' runs beside the merged [1, 2, 3, 10, 11, 12] -> the processes read back, or the refusal
@pytest.mark.parametrize("parts, processes", [
    pytest.param([[1, 2, 3], [10, 11, 12]], ((1, 2, 3), (10, 11, 12)), id="process-index-restored"),
    pytest.param([[1, 2, 3], [10, 11]], "artifact_invalid: c.timeNs: the process files hold 5 runs that are not the 6 runs of the merged benchmark.json",
                 id="a-short-process-file-is-refused"),
])
def test_per_process_files(tmp_path, parts, processes):
    merged = tmp_path / "benchmark.json"
    merged.write_text(json.dumps({"cases": [_case([1, 2, 3, 10, 11, 12])]}))
    files = [tmp_path / f"p{n}.json" for n in range(1, len(parts) + 1)]
    for f, runs in zip(files, parts):
        f.write_text(json.dumps({"cases": [_case(runs)]}))
    try:
        _, m, _ = read_results(merged, {}, files)
    except ValueError as e:
        assert str(e) == processes
        return
    assert (m["c"]["timeNs"].processes, m["c"]["timeNs"].n) == (processes, 6)
