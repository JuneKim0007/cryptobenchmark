"""The thermal gate's hold returns False on an unreadable temperature: the case launch skips the case, the warm-up and the energy dry
pass are skipped, the device never instrumented for them."""
import pytest

from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement import benchmark
from cryptobench.stages.measurement.session import dynamic_temperature, warmup
from test_device_benchmark_flow import measured
from test_thermal_gate import CASE, Heat

WARMUP_SKIPPED = "warmup_skipped: temperature_unreadable; measuring without a warm-up"


def blind_for(monkeypatch, heat, label):
    """The temperature is unreadable while the gate holds `label`, readable everywhere else."""
    real, held = dynamic_temperature.DynamicTemperature.hold, []

    def hold(self, case):
        if case != label:
            return real(self, case)
        heat.unreadable = set(range(heat.reads + 1, heat.reads + 100))
        try:
            held.append(real(self, case))
        finally:
            heat.unreadable = set()
        return held[-1]
    monkeypatch.setattr(dynamic_temperature.DynamicTemperature, "hold", hold)
    return held


CASES = ["instrument CryptoBenchmark a", "instrument CryptoBenchmark b"]


class Unreadable:
    """A gate whose every hold finds no temperature; held names what it was asked to hold."""

    def __init__(self):
        self.held = []

    def hold(self, label):
        self.held.append(label)
        return False


class NoDevice:
    def instrument(self, *_arguments, **_options):
        raise AssertionError("instrumented although the temperature was unreadable")


def warm_up_alone(capsys):
    """warmup.run on its own: nothing warmed, the device never instrumented, exactly one problem."""
    gate, problems = Unreadable(), []
    with kept_in(problems):
        warmed = warmup.run(NoDevice(), "CryptoBenchmark", [], ["a", "b"], [], {"run": {"warmup": {"iterations": 5, "jobs": [], "cases": 3}}},
                            gate, dict, problems)
    assert (warmed, gate.held, problems) == ([], ["warm-up"], [WARMUP_SKIPPED])
    assert f"notice: {WARMUP_SKIPPED}" in capsys.readouterr().out


@pytest.mark.parametrize("label, run, problems, notice, instrumented", [
    ("warm-up", {"warmup": {"iterations": 5, "jobs": [], "cases": 3}},
     ["temperature_unreadable: warm-up: thermal_unavailable: fake", WARMUP_SKIPPED], f"notice: {WARMUP_SKIPPED}", CASES),
    ("energy dry pass", {"harness": {"energy": {"capture": "dry"}}}, ["temperature_unreadable: energy dry pass: thermal_unavailable: fake"], None, []),
    ("warm-up", None, None, None, None),
], ids=["before-the-warm-up", "before-the-energy-dry-pass", "warmup-run-alone-never-instruments"])
def test_an_unreadable_temperature_skips_what_the_gate_held(tmp_path, monkeypatch, capsys, label, run, problems, notice, instrumented):
    if run is None:
        return warm_up_alone(capsys)
    held = blind_for(monkeypatch, Heat(monkeypatch), label)
    dry = []
    monkeypatch.setattr(benchmark.EnergySession, "dry_pass", lambda *_arguments, **_options: dry.append("dry pass"))
    phone, _files, found, _results = measured(tmp_path, monkeypatch, CASE | run)
    assert held == [False] and dry == [] and found[:len(problems)] == problems
    assert not [a for a in phone.arguments if warmup.WARMUP_PASS in a]
    assert [s for s in phone.log if s.startswith("instrument ")][-2:] == instrumented
    assert notice is None or notice in capsys.readouterr().out
