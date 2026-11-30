"""Hooks around a device session that fail: a case hook costs its case, a process hook closes what opened, Ctrl-C stops the device."""
import json

import pytest

from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement.session import measure as measure_session
from cryptobench.stages.measurement.validation.expectation import Expectation
from testkit.fakes.device import UNGATED, Phone, Recorded, listed

A, B, C = (f"instrument CryptoBenchmark {case}" for case in "abc")


def session(phone, tmp_path, hooks, problems):
    """One process over the hooks, converting after it; test_warning_lines drives it too."""
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None),
                                after_process=lambda process: phone.log.append("convert"))
    with kept_in(problems):
        return measure_session.run_session(phone, plan, 1, hooks, lambda _repetition: tmp_path / "benchmark", problems)


def failing_b(step):
    """outer and inner around every case, inner failing at step for case b."""
    return (("a", "b", "c"), [("outer", None, None), ("inner", step, "b")], {}, None, {
        "problems": [f"case_failed: b: hook: hook_failed: Recorded.{step}: RuntimeError: inner {step} broke"], "data": ["measure[a]", "measure[c]"],
        "instrumented": [A, C] if step == "before_case" else [A, B, C],
        "around_b": ["outer.before_case b", "inner.before_case b", "outer.after_case b"] if step == "before_case" else
                    ["outer.before_case b", "inner.before_case b", "inner.after_case b", "outer.after_case b"],
        "tail": ["inner.after_process", "outer.after_process", "convert"]})


# (cases, hooks (name, failing step, its case), Phone knobs, raised (type, match)) -> expect
ROWS = {
    "a-failing-before-case-costs-that-case-only": failing_b("before_case"),
    "a-failing-after-case-costs-that-case-only": failing_b("after_case"),
    "a-case-hook-failing-every-case-fails-the-process": (("a",), [("only", "before_case", "a")], {}, (measure_session.DeviceError,
                                                         "hook_failed: Recorded.before_case"), {}),
    "a-process-hook-failing-to-start-closes-what-opened": (("a",), [("window", None, None), ("clocks", "before_process", None), ("later", None, None)],
                                                          {}, (RuntimeError, "clocks before_process broke"), {
        "steps": ["window.before_process", "clocks.before_process", "clocks.abandon", "window.abandon"], "instrumented": []}),
    "a-process-hook-failing-to-close-lets-the-others-close-and-convert": (("a", "b"), [("window", None, None), ("clocks", "after_process", None),
                                                                                       ("thermal", None, None)], {}, (RuntimeError, "clocks after_process broke"), {
        "tail": ["thermal.after_process", "clocks.after_process", "window.after_process", "convert"], "data_file": True}),
    "ctrl-c-during-a-case-stops-the-device-then-closes": (("a", "b"), [("window", None, None)], {"stop_at": {"launch": 2}}, (KeyboardInterrupt, None), {
        "tail": ["window.before_case b", "force-stop", "window.abandon"]}),
    "an-error-not-an-interrupt-leaves-the-device-alone": (("a",), [("clocks", "before_process", None)], {}, (RuntimeError, None), {"force_stop": False}),
}


@pytest.mark.parametrize("cases, hooks, knobs, raised, expect", ROWS.values(), ids=ROWS.keys())
def test_a_failing_hook(tmp_path, cases, hooks, knobs, raised, expect):
    phone, problems = Phone(tmp_path, cases=cases, **knobs), []
    run = lambda: session(phone, tmp_path, [Recorded(phone, name, fails, case) for name, fails, case in hooks], problems)
    if raised:
        with pytest.raises(raised[0], match=raised[1]):
            run()
    else:
        run()
    hook_steps = [line for line in phone.log if "." in line or line in ("convert", "force-stop")]
    data = tmp_path / "benchmark/benchmarkData.json"
    checks = {
        "problems": lambda: problems, "data": lambda: [b["name"] for b in json.loads(data.read_text())["benchmarks"]],
        "instrumented": lambda: [s for s in phone.log if s.startswith("instrument")], "around_b": lambda: [s for s in hook_steps if s.endswith(" b")],
        "tail": lambda: hook_steps[-len(expect["tail"]):], "steps": lambda: hook_steps, "data_file": data.is_file,
        "force_stop": lambda: "force-stop" in phone.log,
    }
    assert {key: checks[key]() for key in expect} == expect
