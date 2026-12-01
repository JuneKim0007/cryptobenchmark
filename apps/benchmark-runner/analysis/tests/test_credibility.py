import json
import random

import pytest

import credibility
from testkit.compare import Band
from cryptobench.shared.stats import inference
from cryptobench.shared.stats.equations import median_ranks

PROCESSES = 20


def case(cid, variant, samples, energy=None):
    metrics = {"timeNs": {"iterations": 10, "runs": samples}}
    if energy is not None:
        metrics["energyJ"] = {"runs": [energy], "kind": "measured"}
    return {"id": f"{cid}_{variant}", "variant": variant, "metrics": metrics}


def processes(tmp_path, ramp=0.3):
    """Item a: notFixed at 1.5x fixed; process p's time samples center on 100 + p. Item b: every process ramps up."""
    rng, files = random.Random(5), []
    for p in range(PROCESSES):
        steady = [100 + p + rng.gauss(0, 0.2) for _ in range(30)]
        drifting = [200 * (1 + ramp * i / 29) + rng.gauss(0, 0.2) for i in range(30)]
        cases = [case("a", "fixed", steady, energy=1e-5 * (1 + p / 100)), case("a", "notFixed", [1.5 * v for v in steady], energy=1.5e-5 * (1 + p / 100)),
                 case("b", "fixed", drifting)]
        file = tmp_path / f"process-{p + 1}.json"
        file.write_text(json.dumps({"cases": cases}))
        files.append(file)
    return files


def rows_by(rows, cid, metric):
    return next(r for r in rows if r["case"] == cid and r["metric"] == metric)


def built(tmp_path, **options):
    return credibility.build(processes(tmp_path, **options))


def written(tmp_path, count):
    out = tmp_path / "out"
    credibility.write(out, processes(tmp_path)[:count])
    return out


def said(out, words):
    return [line for line in (out / "credibility.md").read_text().splitlines() if words in line]


LOW, HIGH, COVERAGE = median_ranks(PROCESSES)
ROW = ("n", "ranks", "coverage", "median", "ciLow", "ciHigh", "shapiroP", "qq")

# id, how many process files, the a_fixed timeNs row's fields (ROW order) and its energyJ row's withinCov
CASE_ROWS = [
    ("each-process-one-value-interval-reads-binomial-ranks", PROCESSES,
     (PROCESSES, [LOW, HIGH], COVERAGE, pytest.approx(100 + (PROCESSES - 1) / 2, abs=0.5), pytest.approx(100 + LOW - 1, abs=0.5),
      pytest.approx(100 + HIGH - 1, abs=0.5), Band(0, 1), Band(0, 1)), None),
    ("one-process-still-a-row-without-tests", 1, (1, [1, 1], 0.0, *[pytest.approx(100, abs=0.5)] * 3, None, None), None),
]


@pytest.mark.parametrize("count, fields, within", [pytest.param(*row[1:], id=row[0]) for row in CASE_ROWS])
def test_case_row(tmp_path, count, fields, within):
    rows = credibility.build(processes(tmp_path)[:count])[1]
    row = rows_by(rows, "a_fixed", "timeNs")
    assert tuple(row[k] for k in ROW) == fields
    assert rows_by(rows, "a_fixed", "energyJ")["withinCov"] == within


def test_each_row_carries_r_its_critical_value_and_a_verdict(tmp_path):
    row = rows_by(built(tmp_path)[1], "a_fixed", "timeNs")
    assert (row["qqCritical"], row["qqPass"]) == (inference.qq_critical(PROCESSES), row["qq"] >= row["qqCritical"])


def test_a_known_ratio_comes_back_with_a_large_effect(tmp_path):
    pairs = built(tmp_path)[2]
    assert [(p["pair"], p["metric"], p["ratio"], p["ratioLow"], p["ratioHigh"], p["cliffsDelta"], p["magnitude"], p["mannWhitneyP"])
            for p in sorted(pairs, key=lambda p: p["metric"])] == [
        (name, metric, pytest.approx(1.5, abs=1e-9), Band(hi=1.5), Band(lo=1.5), 1.0, "large", Band(hi=1e-6))
        for name, metric in (("a", "energyJ"), ("a", "timeNs"))]


# id, the ramp of item b, its timeNs row's (driftFlag, drifting, driftRatio)
DRIFT = [
    ("drifting-processes-flagged", 0.3, (True, PROCESSES, Band(lo=1.15))),
    ("a-small-ramp-below-the-limit-is-not-drift", 0.03, (False, 0, Band(hi=1.15))),
]


@pytest.mark.parametrize("ramp, drift", [pytest.param(*row[1:], id=row[0]) for row in DRIFT])
def test_drift(tmp_path, ramp, drift):
    rows = built(tmp_path, ramp=ramp)[1]
    found = rows_by(rows, "b_fixed", "timeNs")
    steady = rows_by(rows, "a_fixed", "timeNs")
    assert (found["driftFlag"], found["drifting"], found["driftRatio"]) == drift and (steady["driftFlag"], steady["drifting"]) == (False, 0)


# id, how many process files, the read of the written folder, its value
REPORT = [
    ("the-report-records-the-seed-and-a-qq-plot-per-case", PROCESSES,
     lambda out: (json.loads((out / "credibility.json").read_text())["bootstrap"], len(said(out, f"seed {inference.BOOTSTRAP_SEED}")),
                  sorted(p.name for p in (out / "qq").iterdir())),
     ({"seed": inference.BOOTSTRAP_SEED, "resamples": inference.BOOTSTRAP_RESAMPLES}, Band(lo=1), ["a_fixed.png", "a_notFixed.png", "b_fixed.png"])),
    ("too-few-processes-qq-not-meaningful", 5, lambda out: (len(said(out, "n < 8: not meaningful")), (out / "qq").exists()), (Band(lo=1), False)),
]


@pytest.mark.parametrize("count, read, value", [pytest.param(*row[1:], id=row[0]) for row in REPORT])
def test_report(tmp_path, count, read, value):
    assert read(written(tmp_path, count)) == value
