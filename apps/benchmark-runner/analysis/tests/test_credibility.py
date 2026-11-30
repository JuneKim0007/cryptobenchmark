import json
import random

import pytest

import credibility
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


def interval(rows):
    row = rows_by(rows, "a_fixed", "timeNs")
    low, high, coverage = median_ranks(PROCESSES)
    return (row["n"] == PROCESSES, row["ranks"] == [low, high], row["coverage"] == coverage, abs(row["median"] - (100 + (PROCESSES - 1) / 2)) < 0.5,
            abs(row["ciLow"] - (100 + low - 1)) < 0.5, abs(row["ciHigh"] - (100 + high - 1)) < 0.5, rows_by(rows, "a_fixed", "energyJ")["withinCov"])


def ratios(pairs):
    return ({(p["pair"], p["metric"]) for p in pairs},
            [(abs(p["ratio"] - 1.5) < 1e-9, p["ratioLow"] <= 1.5 <= p["ratioHigh"], p["cliffsDelta"], p["magnitude"], p["mannWhitneyP"] < 1e-6)
             for p in pairs])


def drift(rows):
    drifting, steady = rows_by(rows, "b_fixed", "timeNs"), rows_by(rows, "a_fixed", "timeNs")
    return (drifting["driftFlag"], drifting["drifting"], drifting["driftRatio"] > 1.15, steady["driftFlag"], steady["drifting"])


def written(tmp_path, count):
    out = tmp_path / "out"
    credibility.write(out, processes(tmp_path)[:count])
    return out


def report(out):
    data = json.loads((out / "credibility.json").read_text())
    return (data["bootstrap"], f"seed {inference.BOOTSTRAP_SEED}" in (out / "credibility.md").read_text(), sorted(p.name for p in (out / "qq").iterdir()))


def verdict(rows):
    row = rows_by(rows, "a_fixed", "timeNs")
    return (row["qqCritical"] == inference.qq_critical(PROCESSES), row["qqPass"] == (row["qq"] >= row["qqCritical"]))


def built(tmp_path, **options):
    return credibility.build(processes(tmp_path, **options))


# id, the read over the process files, its value
READS = [
    ("each-process-one-value-interval-reads-binomial-ranks", lambda t: interval(built(t)[1]), (True,) * 6 + (None,)),
    ("a-known-ratio-comes-back-with-a-large-effect", lambda t: ratios(built(t)[2]),
     ({("a", "timeNs"), ("a", "energyJ")}, [(True, True, 1.0, "large", True)] * 2)),
    ("drifting-processes-flagged-steady-not", lambda t: drift(built(t)[1]), (True, PROCESSES, True, False, 0)),
    ("a-small-ramp-below-the-limit-is-not-drift", lambda t: rows_by(built(t, ramp=0.03)[1], "b_fixed", "timeNs")["drifting"], 0),
    ("the-report-records-the-seed-and-a-qq-plot-per-case", lambda t: report(written(t, PROCESSES)),
     ({"seed": inference.BOOTSTRAP_SEED, "resamples": inference.BOOTSTRAP_RESAMPLES}, True, ["a_fixed.png", "a_notFixed.png", "b_fixed.png"])),
    ("one-process-still-a-row-without-tests",
     lambda t: (lambda r: (r["n"], r["shapiroP"], r["qq"]))(rows_by(credibility.build(processes(t)[:1])[1], "a_fixed", "timeNs")), (1, None, None)),
    ("too-few-processes-qq-not-meaningful",
     lambda t: (lambda out: ("n < 8: not meaningful" in (out / "credibility.md").read_text(), (out / "qq").exists()))(written(t, 5)), (True, False)),
    ("each-row-carries-r-its-critical-value-and-a-verdict", lambda t: verdict(built(t)[1]), (True, True)),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in READS])
def test_credibility(tmp_path, read, value):
    assert read(tmp_path) == value
