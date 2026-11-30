"""One case's launch loop on scripted pulled files: a rule failure is rejected and retried; a short energy window is launched once more
aiming at 1.5 x the minimum, separate from the retries, and still short is short_window."""
import json

import pytest
import yaml

from cryptobench.stages.measurement.session import failed as case_failed, window
from cryptobench.stages.measurement.validation import expectation
from testkit.flows.launch_loop import launch_loop, pulled_file

ENERGY = expectation.Expectation("energy", 10, 5)


def sizing():
    return window.MinWindow(5, 10, lambda samples: ("-e", "cryptobench.samples", str(samples)))


def got(repeat=70_000, runs=None):
    return lambda file: pulled_file(file, repeat=repeat, **({"runs": runs, "warmup": 1} if runs else {})) and None


def crashed(file):
    file.unlink(missing_ok=True)
    return case_failed.failure("a", "crash", case_failed.CRASH, "Process crashed.")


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
