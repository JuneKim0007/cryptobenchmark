"""Hooks around a device session that fail: a case hook costs its case, a process hook closes what opened, Ctrl-C stops the device."""
import json

import pytest

from cryptobench.stages.measurement.session import measure as measure_session  # noqa: E402
from fake_phone import listed, UNGATED, Phone  # noqa: E402
from cryptobench.stages.measurement.validation.expectation import Expectation
from cryptobench.shared.log.problems import kept_in


class Recorded(measure_session.Hooks):
    """Logs every step to the phone's log; raises at the step and case named."""

    def __init__(self, phone, name, fails=None, case=None, error=RuntimeError):
        self.phone, self.name, self.fails, self.case, self.error = phone, name, fails, case, error

    def step(self, step, case=None):
        self.phone.log.append(f"{self.name}.{step}" + (f" {case}" if case else ""))
        if step == self.fails and case == self.case:
            raise self.error(f"{self.name} {step} broke")

    def before_process(self, process):
        self.step("before_process")

    def before_case(self, process, case):
        self.step("before_case", case)

    def after_case(self, process, case, failure):
        self.step("after_case", case)

    def after_process(self, process):
        self.step("after_process")

    def abandon(self, process):
        self.phone.log.append(f"{self.name}.abandon")


def session(phone, tmp_path, hooks, problems):
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), after_process=lambda process: phone.log.append("convert"))
    with kept_in(problems):
        return measure_session.run_session(phone, plan, 1, hooks, lambda _repetition: tmp_path / "benchmark", problems)


def hook_steps(phone):
    return [line for line in phone.log if "." in line or line in ("convert", "force-stop")]


@pytest.mark.parametrize("step", ["before_case", "after_case"])
def test_a_case_hook_that_fails_costs_that_case_only(tmp_path, step):
    phone, problems = Phone(tmp_path, cases=("a", "b", "c")), []
    hooks = [Recorded(phone, "outer"), Recorded(phone, "inner", fails=step, case="b")]
    process, = session(phone, tmp_path, hooks, problems)
    assert problems == [f"case_failed: b: hook: hook_failed: Recorded.{step}: RuntimeError: inner {step} broke"]
    assert [b["name"] for b in json.loads(process.data.read_text())["benchmarks"]] == ["measure[a]", "measure[c]"]
    ran = [s for s in phone.log if s.startswith("instrument")]
    assert ran == (["instrument CryptoBenchmark a", "instrument CryptoBenchmark c"] if step == "before_case" else
                   ["instrument CryptoBenchmark a", "instrument CryptoBenchmark b", "instrument CryptoBenchmark c"])
    around_b = [s for s in hook_steps(phone) if s.endswith(" b")]
    assert around_b == (["outer.before_case b", "inner.before_case b", "outer.after_case b"] if step == "before_case" else
                        ["outer.before_case b", "inner.before_case b", "inner.after_case b", "outer.after_case b"])
    assert hook_steps(phone)[-3:] == ["inner.after_process", "outer.after_process", "convert"]


def test_a_case_hook_failing_on_every_case_fails_the_process_as_every_failed_case_does(tmp_path):
    phone = Phone(tmp_path, cases=("a",))
    with pytest.raises(measure_session.DeviceError, match="hook_failed: Recorded.before_case"):
        session(phone, tmp_path, [Recorded(phone, "only", fails="before_case", case="a")], [])


def test_a_process_hook_that_fails_to_start_closes_what_the_hooks_before_it_opened(tmp_path):
    phone = Phone(tmp_path, cases=("a",))
    hooks = [Recorded(phone, "window"), Recorded(phone, "clocks", fails="before_process"), Recorded(phone, "later")]
    with pytest.raises(RuntimeError, match="clocks before_process broke"):
        session(phone, tmp_path, hooks, [])
    assert hook_steps(phone) == ["window.before_process", "clocks.before_process", "clocks.abandon", "window.abandon"]
    assert not [s for s in phone.log if s.startswith("instrument")]


def test_a_process_hook_that_fails_to_close_still_lets_the_others_close_and_the_data_convert(tmp_path):
    phone = Phone(tmp_path, cases=("a", "b"))
    hooks = [Recorded(phone, "window"), Recorded(phone, "clocks", fails="after_process"), Recorded(phone, "thermal")]
    with pytest.raises(RuntimeError, match="clocks after_process broke"):
        session(phone, tmp_path, hooks, [])
    assert hook_steps(phone)[-4:] == ["thermal.after_process", "clocks.after_process", "window.after_process", "convert"]
    assert (tmp_path / "benchmark/benchmarkData.json").is_file()


def test_ctrl_c_during_a_case_stops_the_test_on_the_device_then_closes_the_hooks(tmp_path, monkeypatch):
    phone = Phone(tmp_path, cases=("a", "b"))
    measured = phone.instrument

    def interrupted(test_class, *arguments, step="instrument"):
        if "b" in arguments:
            raise KeyboardInterrupt
        return measured(test_class, *arguments, step=step)
    monkeypatch.setattr(phone, "instrument", interrupted)
    with pytest.raises(KeyboardInterrupt):
        session(phone, tmp_path, [Recorded(phone, "window")], [])
    assert hook_steps(phone)[-3:] == ["window.before_case b", "force-stop", "window.abandon"]


def test_an_error_that_is_not_an_interrupt_leaves_the_device_alone(tmp_path):
    phone = Phone(tmp_path, cases=("a",))
    with pytest.raises(RuntimeError):
        session(phone, tmp_path, [Recorded(phone, "clocks", fails="before_process")], [])
    assert "force-stop" not in phone.log
