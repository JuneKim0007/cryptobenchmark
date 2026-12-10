"""The run's problems against the ones e31ba340 wrote for the same fake runs (golden/problems_base.yaml, written there with UPDATE_GOLDEN=1):
nothing is lost, and what is added is a documented very_important code."""
import os
import pathlib
import types

import pytest
import yaml

from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement import benchmark
from cryptobench.stages.measurement.session import blocks
from testkit.fakes.device import OK, Phone
from test_device_benchmark_flow import RefusingPhone, measured
from test_rerun_safety import Rerun, manifest_of
from test_thermal_gate import CASE, GATE, RUN, Heat

BASE = pathlib.Path(__file__).with_name("golden") / "problems_base.yaml"
# codes whose lines became problems with the problems target; a renamed line maps to its new start
ADDED = ("case_skipped: ", "cpu_pin_failed: ", "short_window: ", "boot_changed: ", "block_unverified: ", "identity_changed: ", "not_converted: ",
         "not_merged: ", "energy_not_joined: ", "runtime_differs: ", "errors_suppressed: ", "rails_packets_skipped: ", "rails_buffer_full: ",
         "energy_case_invalid: ", "energy_case_flagged: ", "temperature_unpollable: ", "run_incomplete: ")
RENAMED = {"TEMPERATURE SET BUT DEVICE CAN'T POLL: ": "temperature_unpollable: ",
           "case_failed: crash: INSTRUMENTATION_RESULT: ": "case_failed: crash: crash: INSTRUMENTATION_RESULT: "}


class UnpinnedPhone(Phone):
    def pulled(self, remote, local, check):
        if remote.endswith("cpu-pins.yaml"):
            pathlib.Path(local).write_text("a: {failed: sched_setaffinity EINVAL}\n")
            return OK
        return super().pulled(remote, local, check)


def crash_unpinned(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch, UnpinnedPhone(tmp_path, cases=("a", "crash", "b"), crash=("crash",)))
    rerun({"launchRetries": 1})
    return manifest_of(rerun.device)["problems"]


def all_refused(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch, RefusingPhone(tmp_path))
    rerun()
    return manifest_of(rerun.device)["problems"]


def unpollable(tmp_path, monkeypatch):
    Heat(monkeypatch, start=50.0, available=False, reason="simulated_device")
    return measured(tmp_path, monkeypatch, CASE)[2]


def host_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark.gradle_runner, "run", lambda *_a, **_k: [])
    monkeypatch.setattr(benchmark, "record", lambda *_a, **_k: None)
    document = {"run": {**RUN, "thermalGate": GATE}, "bundledProviders": []}
    with kept_in([]) as problems:
        benchmark.host_cases(types.SimpleNamespace(stacktrace=False, stream=False), document, "c", "t", "e", tmp_path / "b", tmp_path / "p", {}, problems,
                             blocks.Blocks(tmp_path / "b", 10, 1, {}, None, lambda _entry: [], {}), lambda _r, cases: cases)
    return problems


RUNS = {"crash_unpinned": crash_unpinned, "all_refused": all_refused, "unpollable": unpollable, "host_gate": host_gate}


@pytest.mark.parametrize("name", RUNS)
def test_problems_lose_nothing_and_grow_only_by_documented_codes(name, tmp_path, monkeypatch):
    now = RUNS[name](tmp_path, monkeypatch)
    if os.environ.get("UPDATE_GOLDEN"):
        base = yaml.safe_load(BASE.read_text()) if BASE.is_file() else {}
        BASE.write_text(yaml.safe_dump({**base, name: now}, sort_keys=True, width=200))
        return
    before = yaml.safe_load(BASE.read_text())[name]
    renamed = []
    for line in before:
        old = next((start for start in RENAMED if line.startswith(start)), None)
        renamed.append(RENAMED[old] + line[len(old):] if old else line)
    assert set(renamed) <= set(now)
    assert [line for line in set(now) - set(renamed) if not line.startswith(ADDED)] == []
