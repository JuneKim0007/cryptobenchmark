"""One case's launch loop on scripted pulled files: a rule failure is rejected and retried; a short energy window is launched once more
aiming at 1.5 x the minimum, separate from the retries, and still short is short_window."""
import json
import types

import pytest
import yaml

from cryptobench.shared.device.adb import DeviceLost
from cryptobench.stages.measurement import thermal
from cryptobench.stages.measurement.session import clocks_hook, dynamic_temperature, failed as case_failed, launch, measure, window
from cryptobench.stages.measurement.validation import expectation
from testkit.flows.launch_loop import launch_loop, pulled_file

ENERGY = expectation.Expectation("energy", 10, 5)


def sizing():
    return window.MinWindow(5, 10, lambda samples: ("-e", "cryptobench.samples", str(samples)))


def got(repeat=70_000, runs=None):
    return lambda file: pulled_file(file, repeat=repeat, **({"runs": runs, "warmup": 1} if runs else {})) and None


def crashed(file, code="crash"):
    file.unlink(missing_ok=True)
    return case_failed.failure("a", code, case_failed.CRASH, "Process crashed.")


def failed_as(code):
    return lambda file: crashed(file, code)


RELAUNCH = {"samples": 10, "windowSeconds": 2.0, "relaunched": {"samples": 38, "windowSeconds": 7.6}}
# (retries, sized, launch_loop options) and steps: (process folder under the unit, repetition, attempts, expect); the sized rows
# share one MinWindow across their steps
ROWS = [
    ("collapsed-then-good-kept", 2, False, {}, [("benchmark", 1, [got(1), got()], {
        "outcome": None, "launches": 2, "relaunched": [{"case": "a", "attempt": 1, "code": "miscalibrated"}], "rejected": 1,
        "rejected_files": ["a.json", "why.yaml"], "why": ("a", 1, "process-1", "miscalibrated"), "kept_repeat": 70_000})]),
    ("collapsed-three-times-fails", 2, False, {}, [("benchmark", 1, [got(1)] * 3, {
        "outcome": ("case_failed: a: rule: miscalibrated: measure[a]: 1 calls", "rule"), "launches": 3, "rejected": 3,
        "relaunched_attempts": [1, 2], "kept": False})]),
    ("good-runs-once", 2, False, {}, [("benchmark", 1, [got()], {"outcome": None, "launches": 1, "relaunched": [], "rejected": None})]),
    ("long-window-once", 0, True, {}, [("benchmark/process-1", 1, [got(1000, [1e6] * 10)], {
        "outcome": None, "asked": ["10"], "samples": {"a": {"samples": 10, "windowSeconds": 10.0}}})]),
    ("short-window-relaunched-at-1.5x", 0, True, {}, [("benchmark/process-1", 1, [got(1000, [2e5] * 10), got(1000, [2e5] * 38)], {
        "outcome": None, "asked": ["10", "38"], "samples": {"a": RELAUNCH},
        "out": "window:    a: 2.00 s below 5 s; launching again with 38 samples",
        "written": {"schemaVersion": 1, "minWindowSeconds": 5, "cases": {"a": RELAUNCH}}})]),
    ("still-short-flagged-not-again", 0, True, {}, [("benchmark/process-1", 1, [got(1000, [2e5] * 10), got(1000, [1e5] * 38)], {
        "outcome": None, "asked": ["10", "38"], "short": True, "out": "notice: short_window: a: 3.80 s with 38 samples, below 5 s"})]),
    ("relaunch-failing-every-retry-keeps-the-short", 1, True, {"arguments": (), "retried": True}, [("benchmark", 1, [got(1000, [2e5] * 10), crashed, crashed], {
        "outcome": None, "kept_runs": [2e5] * 10, "samples": {"a": {"samples": 10, "windowSeconds": 2.0, "shortWindow": True}},
        "relaunched_codes": ["short_window", "crash"], "decided": {"a": 10},
        "out": "notice: short_window: a: 2.00 s with 10 samples kept, below 5 s; its relaunch failed: case_failed: a: crash: Process crashed."})]),
    ("later-process-launches-the-decided-count", 0, True, {}, [
        ("benchmark/process-1", 1, [got(1000, [2e5] * 10), got(1000, [2e5] * 38)], {"asked": ["10", "38"], "decided": {"a": 38}}),
        ("benchmark/process-2", 2, [got(1000, [1.2e5] * 38)], {
            "outcome": None, "asked": ["38"], "samples": {"a": {"samples": 38, "windowSeconds": 4.56, "shortWindow": True}},
            "out": "notice: short_window: a: 4.56 s with 38 samples, below 5 s; sized by an earlier process"}),
        ("benchmark/process-3", 3, [got(1000, [1e6] * 38)], {"asked": ["38"], "samples": {"a": {"samples": 38, "windowSeconds": 38.0}}})]),
    *[(f"a-failed-launch-named-{code}-spends-the-retries", 2, False, {"retried": True}, [("benchmark", 1, [failed_as(code)] * 3, {
        "outcome": (f"case_failed: a: crash: {code}", "crash"), "launches": 3, "relaunched_codes": [code] * 2})])
      for code in ("short_window", "clock_capped", "device_lost")],
    ("long-first-window-decides-the-count", 0, True, {}, [
        ("benchmark/process-1", 1, [got(1000, [1e6] * 10)], {}),
        ("benchmark/process-2", 2, [got(1000, [2e5] * 10)], {"decided": {"a": 10}, "asked": ["10"]})]),
]


@pytest.mark.parametrize("retries, sized, extra, steps", [row[1:] for row in ROWS], ids=[row[0] for row in ROWS])
def test_launch_loop(tmp_path, monkeypatch, capsys, retries, sized, extra, steps):
    unit, shared = tmp_path / "unit", sizing() if sized else None
    for folder, repetition, attempts, expect in steps:
        options = {**({"sizing": shared, "arguments": ("-e", "cryptobench.samples", "10"), "expectation": ENERGY} if sized else {}), **extra}
        run = launch_loop(monkeypatch, unit, attempts, into=unit / folder, retries=retries, repetition=repetition, **options)
        process, out, kept = run.process, capsys.readouterr().out, unit / folder / "cases/a.json"
        want = expect.get("outcome", "unchecked")
        assert want == "unchecked" or (run.outcome is None if want is None else (run.outcome.line.startswith(want[0]) and run.outcome.cls == want[1]))
        checks = {
            "launches": lambda: len(run.asked), "asked": lambda: [a[-1] for a in run.asked], "relaunched": lambda: process.relaunched,
            "relaunched_attempts": lambda: [r["attempt"] for r in process.relaunched],
            "relaunched_codes": lambda: [r["code"] for r in process.relaunched], "samples": lambda: process.samples,
            "short": lambda: process.samples["a"]["shortWindow"], "decided": lambda: shared.decided,
            "rejected": lambda: len(list((unit / "rejected").iterdir())) if (unit / "rejected").exists() else None,
            "rejected_files": lambda: sorted(p.name for p in next((unit / "rejected").iterdir()).joinpath("process-1").iterdir()),
            "why": lambda: (lambda w: (w["case"], w["attempt"], w["run"], w["findings"][0]["code"]))(
                yaml.safe_load(next((unit / "rejected").iterdir()).joinpath("process-1/why.yaml").read_text())),
            "kept_repeat": lambda: json.loads(kept.read_text())["benchmarks"][0]["repeatIterations"],
            "kept_runs": lambda: json.loads(kept.read_text())["benchmarks"][0]["metrics"]["timeNs"]["runs"], "kept": kept.exists,
            "written": lambda: yaml.safe_load(shared.write(process, tmp_path / "energy-samples.yaml").read_text()),
            "out": lambda: expect["out"] if expect["out"] in out else out, "outcome": lambda: expect["outcome"],
        }
        assert {key: checks[key]() for key in expect} == expect


def test_a_kept_process_seeds_the_counts_and_a_missing_file_seeds_none(tmp_path):
    sized = sizing()
    kept = tmp_path / "energy-samples.yaml"
    kept.write_text(yaml.safe_dump({"schemaVersion": 1, "minWindowSeconds": 5, "cases": {"a": RELAUNCH, "b": {"samples": 10, "windowSeconds": 9.0}}}))
    sized.seeded(tmp_path / "absent.yaml")
    assert sized.decided == {}
    sized.seeded(kept)
    assert sized.decided == {"a": 38, "b": 10} and sized.first("a") == (("-e", "cryptobench.samples", "38"), 38)
    assert sized.first("c") == (("-e", "cryptobench.samples", "10"), 10)


GATE = {"temperatureKeptCelsius": 36.0, "pollSeconds": 10, "pollTerminateSeconds": 1800, "discardLimit": 5, "onDiscardLimit": "nextCase",
        "readRetries": 0, "readRetrySeconds": 1, "startMargin": {"dynamic": True, "initialCelsius": 0.25, "backoffFactor": 2.0,
                                                                "maximumCelsius": 3.0, "cleanRunsToRecover": 10, "recoveryCelsius": 0.05}}
CAPPED, FREE, LOST = {"cpu7": 1800000}, {}, None
LIMIT = "case_failed: a: temperature: temperature_discard_limit: 2 runs discarded ({})", case_failed.TEMPERATURE
# per launch (start caps, end caps, ends hot) or LOST; the discard limit (None: no gate); the outcome, the relaunch codes, the rejected
# why codes, clocks.yaml's entry, process_measured's tail
CAPS = [
    ("capped-at-start-measured-again", [(CAPPED, FREE, False), (FREE, FREE, False)], 5, None, ["clock_capped"], ["clock_capped"], FREE,
     "0 relaunched, 0 short kept, 1 discarded (clock_capped: 1)"),
    ("capped-at-end-measured-again", [(FREE, CAPPED, False), (FREE, FREE, False)], 5, None, ["clock_capped"], ["clock_capped"], FREE,
     "0 relaunched, 0 short kept, 1 discarded (clock_capped: 1)"),
    ("not-capped-kept", [(FREE, FREE, False)], 5, None, [], [], FREE, "0 relaunched, 0 short kept, 0 discarded"),
    ("hot-and-capped-is-hot", [(CAPPED, CAPPED, True), (FREE, FREE, False)], 5, None, ["temperature_discarded"], ["temperature_discarded"], FREE,
     "0 relaunched, 0 short kept, 1 discarded (temperature_discarded: 1)"),
    ("capped-every-launch-stops-at-the-limit", [(CAPPED, CAPPED, False)] * 2, 2, (LIMIT[0].format("clock_capped: 2"), LIMIT[1]),
     ["clock_capped"], ["clock_capped"] * 2, CAPPED, "0 relaunched, 0 short kept, 1 discarded (clock_capped: 1)"),
    ("hot-every-launch-stops-at-the-same-limit", [(FREE, FREE, True)] * 2, 2, (LIMIT[0].format("temperature_discarded: 2"), LIMIT[1]),
     ["temperature_discarded"], ["temperature_discarded"] * 2, FREE, "0 relaunched, 0 short kept, 1 discarded (temperature_discarded: 1)"),
    ("hot-then-capped-share-one-limit", [(FREE, FREE, True), (CAPPED, FREE, False)], 2,
     (LIMIT[0].format("temperature_discarded: 1, clock_capped: 1"), LIMIT[1]), ["temperature_discarded"], ["temperature_discarded", "clock_capped"],
     (CAPPED, FREE), "0 relaunched, 0 short kept, 1 discarded (temperature_discarded: 1)"),
    ("capped-then-lost-then-clean-kept", [(CAPPED, FREE, False), LOST, (FREE, FREE, False)], 5, None, ["clock_capped", "device_lost"],
     ["clock_capped", "device_lost"], FREE, "1 relaunched (device_lost: 1), 0 short kept, 1 discarded (clock_capped: 1)"),
    ("no-gate-caps-kept-and-recorded", [(CAPPED, CAPPED, False)], None, None, [], [], CAPPED, "0 relaunched, 0 short kept, 0 discarded"),
]


def sysfs(caps):
    return "\n".join(f"cpu{n} 1 schedutil 300000 {caps.get(f'cpu{n}', 2400000)} 2400000" for n in (0, 7))


def lost(_file):
    raise DeviceLost("device offline")


@pytest.mark.parametrize("launches, limit, outcome, codes, why, recorded, measured", [row[1:] for row in CAPS], ids=[row[0] for row in CAPS])
def test_a_launch_capped_at_either_end_is_discarded_like_a_hot_one(tmp_path, monkeypatch, capsys, launches, limit, outcome, codes, why,
                                                                   recorded, measured):
    # a lost launch reads the clocks at its start only and is never judged
    reads = [sysfs(caps) for one in launches for caps in ((FREE,) if one is LOST else one[:2])]
    ends = [one[2] for one in launches if one is not LOST]
    skin = lambda celsius: thermal.Reading({"skin": celsius}, 0, "hal", types={"skin": 3})
    monkeypatch.setattr(dynamic_temperature, "thermal", types.SimpleNamespace(read=lambda _d: skin(30.0), poll=lambda _d: skin(37.0 if ends.pop(0) else 30.0)))
    settings = limit and dynamic_temperature.Settings.of({"run": {"thermalGate": GATE | {"discardLimit": limit}}})
    gate = settings and dynamic_temperature.Gate(None, {dynamic_temperature.RUN_GATE: settings}, ("skin",)).session("benchmark")
    clocks = clocks_hook.Clocks(types.SimpleNamespace(shell=lambda _command: reads.pop(0)))
    run = launch_loop(monkeypatch, tmp_path / "unit", [lost if one is LOST else got() for one in launches], gate=gate, hooks=[clocks], retried=True)
    whys = sorted((tmp_path / "unit/rejected").rglob("why.yaml"))
    assert (run.outcome and (run.outcome.line, run.outcome.cls)) == outcome and len(run.asked) == len(launches) and reads == []
    assert [r["code"] for r in run.process.relaunched] == codes
    assert [yaml.safe_load(w.read_text())["findings"][0]["code"] for w in whys] == why
    assert clocks.cases["a"] == dict(zip(("start", "end"), recorded if isinstance(recorded, tuple) else (recorded, recorded)))
    capsys.readouterr()
    measure.counted(run.process, 1)
    assert capsys.readouterr().out.rstrip().endswith(measured)


class Reconnect:
    def __init__(self):
        self.in_a_row = []

    def back(self, _lost, _step, _case, in_a_row):
        self.in_a_row.append(in_a_row)


# (rows spent in turn) -> whether each is launched again, the losses in a row each device_lost reached
BOUNDS = [
    ("heat-and-caps-share-the-discard-limit", [launch.HOT, launch.CAPPED, launch.HOT], [True, True, False], []),
    ("a-short-window-is-launched-again-once", [launch.SHORT, launch.SHORT], [True, False], []),
    ("any-other-fail-spends-the-retries", [launch.OTHER] * 3, [True, True, False], []),
    ("a-lost-device-waits-its-losses-count-in-a-row", [launch.LOST, launch.LOST, launch.OTHER, launch.LOST], [True, True, True, True], [1, 2, 1]),
]


@pytest.mark.parametrize("rows, again, losses", [row[1:] for row in BOUNDS], ids=[row[0] for row in BOUNDS])
def test_each_launch_again_is_bounded_by_its_row(rows, again, losses):
    reconnect = Reconnect()
    plan = types.SimpleNamespace(gate=types.SimpleNamespace(discard_limit=3), reconnect=reconnect, retries=2)
    budget = launch.Budget.of(plan, "a")
    assert [budget.spend(row, OSError("lost") if row is launch.LOST else None) for row in rows] == again
    assert reconnect.in_a_row == losses
