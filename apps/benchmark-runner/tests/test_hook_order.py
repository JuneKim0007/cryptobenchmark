"""The production order of a device session's hooks, outermost first, per pass, as measuring.timed_hooks and benchmark build it."""
import pytest

from cryptobench.stages.measurement import benchmark
from cryptobench.stages.measurement.session import measure as measure_session
from cryptobench.stages.measurement.session import thermal_hook
from test_device_benchmark_flow import MEASURED, measured
from test_thermal_gate import CASE, Heat

TIMED = ["Cooldown", "Clocks", "Thermal"]


def dry_only(monkeypatch):
    # the dry pass alone lists the device plan its pull then brings
    monkeypatch.setattr(benchmark.EnergySession, "dry_pass", lambda session, *_arguments: session.device.listing() or "")
    monkeypatch.setattr(benchmark, "dry_skips", lambda *_arguments, **_options: None)


def gate_history_only(sessions):
    (plan, _names, hooks), = sessions
    assert isinstance(hooks[2], thermal_hook.Thermal) and hooks[2].history is plan.gate.history
    assert not any(plan.gate in vars(hook).values() for hook in hooks)


@pytest.mark.parametrize("run, setup, orders, check", [
    ({}, None, [TIMED], None),
    (MEASURED, None, [["EnergyCapture", *TIMED], TIMED], None),
    ({"harness": {"energy": {"capture": "dry"}}}, dry_only, [["EnergyCapture"]], None),
    (CASE, Heat, [TIMED], gate_history_only),
], ids=["timed-without-energy-cooldown-clocks-thermal", "measured-energy-capture-outermost-in-its-own-pass-only",
        "a-dry-capture-alone-only-the-energy-hook", "gated-same-order-no-hook-holds-the-gate-only-its-history"])
def test_hook_order(tmp_path, monkeypatch, run, setup, orders, check):
    if setup:
        setup(monkeypatch)
    sessions, real = [], measure_session.run_session

    def recorded(device, plan, repetitions, hooks, folder, problems):
        sessions.append((plan, [type(h).__name__ for h in hooks], hooks))
        return real(device, plan, repetitions, hooks, folder, problems)
    monkeypatch.setattr(measure_session, "run_session", recorded)
    measured(tmp_path, monkeypatch, run)
    assert [names for _plan, names, _hooks in sessions] == orders
    if check:
        check(sessions)
