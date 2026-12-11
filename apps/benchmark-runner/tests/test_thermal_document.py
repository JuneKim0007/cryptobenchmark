"""thermal.json as the session hooks write it, byte for byte; tests/contracts/runner/thermal.json is the file the Kotlin reader test reads too."""
import json, pathlib

import pytest

from testkit.fakes import device as fake_phone
from cryptobench.shared import paths
from test_thermal_gate import CASE, Heat
from test_device_benchmark_flow import measured
from testkit import repo_files

GOLDEN = repo_files.RUNNER / paths.THERMAL


def no_gate(text):
    document = json.loads(text)
    assert list(document) == ["schemaVersion", "process", "cases", "gate"] and text.endswith('\n "gate": null\n}')
    assert all("gate" not in reading for reading in document["cases"].values())


# hot start: 19 polls, 190 s of waiting before a; reading 22 (a's start, after the process start, the hold and the polls) is unreadable,
# so a carries a note
@pytest.mark.parametrize("heat, run, written", [
    ({"start": 45.0, "rise": 0.1, "cooling": 0.05, "unreadable": (22,)}, CASE, {"benchmark/thermal.json": GOLDEN}),
    ({}, {}, {"benchmark/thermal.json": no_gate}),
    ({"start": 45.0, "cooling": 0.05}, CASE | {"processRepetitions": 2}, {
        "benchmark/process-1/thermal.json": {"waitedSeconds": 190.0, "target": 35.75, "discards": 0},
        "benchmark/process-2/thermal.json": {"waitedSeconds": 0.0, "target": 35.75, "discards": 0}}),
], ids=["a-gated-run-with-one-unreadable-start-writes-the-shared-golden", "without-a-gate-a-null-gate-and-no-case-has-one",
        "each-process-writes-only-its-own-gate-records"])
def test_thermal_json(tmp_path, monkeypatch, heat, run, written):
    Heat(monkeypatch, **heat)
    _phone, _files, problems, results = measured(tmp_path, monkeypatch, run)
    for name, expected in written.items():
        text = (results / name).read_text()
        if expected is GOLDEN:
            assert problems == [] and text == GOLDEN.read_text()
        elif callable(expected):
            expected(text)
        else:
            assert json.loads(text)["cases"]["a"]["gate"] == expected


def test_convert_reads_the_gate_keys(tmp_path, monkeypatch):
    seen, real = [], fake_phone.fake_convert

    def convert(phone, arguments, words, names):
        seen.append(json.loads(pathlib.Path(arguments.split("--thermal=")[1].split()[0]).read_text()))
        return real(phone, arguments, words, names)
    monkeypatch.setattr(fake_phone, "fake_convert", convert)
    Heat(monkeypatch)
    measured(tmp_path, monkeypatch, CASE)
    [document] = seen
    assert document["gate"] == {"sensors": ["skin"], "kept": 36.0, "from": "run.thermalGate"} and all("gate" in r for r in document["cases"].values())


