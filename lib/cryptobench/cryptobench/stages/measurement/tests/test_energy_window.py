"""The energy hook around a device process: the window spans the device run, joules comes after it, a failed energy step costs only energy."""
import contextlib

from cryptobench.stages.measurement.energy import steps as energy_stage
from cryptobench.stages.measurement.energy.session import EnergySession
from cryptobench.shared.errors.failures import EnergyError  # noqa: E402
from cryptobench.stages.measurement.session import measure as measure_session  # noqa: E402
from cryptobench.stages.measurement.session import energy_hook  # noqa: E402
from cryptobench.shared.device.adb import DeviceError  # noqa: E402
from fake_phone import Energy, listed, UNGATED, Phone  # noqa: E402
from cryptobench.stages.measurement.validation.expectation import Expectation


class Session:

    def __init__(self, phone, failing):
        self.phone, self.failing, self.device = phone, failing, phone

    def pull_traces(self, _traces, fresh=True):
        self.phone.log.append("pull traces")
        if "pull" in self.failing:
            raise DeviceError("adb pull x: device offline")
        return 0

    def cleared(self):
        self.phone.log.append("clear stale")
        if "clear" in self.failing:
            raise DeviceError("adb shell pidof: device offline")


class FailingEnergy(Energy):

    def joules(self, *_paths):
        super().joules()
        raise EnergyError("apps/benchmark-runner/energy/energy.py: boom")


def run(tmp_path, captures, failing=(), problems=None, timed=True):
    phone = Phone(tmp_path, cases=("a",))
    source = (FailingEnergy if "joules" in failing else Energy)(phone)
    dry = lambda _into, guarded: phone.log.append(f"dry guarded={guarded}")
    hook = energy_hook.EnergyCapture(source, Session(phone, failing), captures, tmp_path, tmp_path, [] if problems is None else problems, dry, timed)
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), timed=timed)
    measure_session.run_session(phone, plan, 1, [hook], lambda _r: tmp_path / "benchmark", [] if problems is None else problems)
    return [line for line in phone.log if line in ("window open", "window close", "joules", "pull traces", "clear stale") or line.startswith(("dry", "instrument"))]


def test_measured_and_dry_run_inside_the_window_and_joules_after_it(tmp_path):
    assert run(tmp_path, {"measured", "dry"}) == ["window open", "clear stale", "instrument CryptoBenchmark a", "pull traces", "pull traces",
                                                  "dry guarded=True", "window close", "joules"]


def test_a_dry_only_run_measures_nothing_timed_and_its_dry_pass_is_the_measurement(tmp_path):
    assert run(tmp_path, {"dry"}, timed=False) == ["window open", "dry guarded=False", "window close", "joules"]


def test_a_failed_energy_step_is_one_recorded_line(tmp_path):
    problems = []
    calls = run(tmp_path, {"measured"}, failing=("pull", "joules", "clear"), problems=problems)
    assert calls == ["window open", "clear stale", "instrument CryptoBenchmark a", "pull traces", "pull traces", "window close", "joules"]
    # the stale-session clearing, the per-case pull and the per-process pull each record their own failure
    assert len(problems) == 4 and all(line.startswith("energy_failed: ") for line in problems)


class Shell:
    """perfetto pids as pidof prints them; every shell and push recorded."""

    def __init__(self, pids):
        self.pids, self.calls = pids, []

    def shell(self, command):
        self.calls.append(command)
        if command.startswith("pidof"):
            return self.pids
        return "  1234\n" if "--background-wait" in command else ""

    def run(self, *arguments):
        self.calls.append(" ".join(map(str, arguments)))


def test_stale_perfetto_sessions_are_stopped_and_the_running_rails_session_kept(tmp_path):
    device = Shell("77 1234 88\n")
    session = EnergySession(device)
    config = tmp_path / "rails.pbtx"
    config.write_text("")
    with session.traced(config, "/remote"):
        device.calls.clear()
        session.cleared()
    stops = [c for c in device.calls if c.startswith("kill")]
    assert stops[0].startswith("kill 77 88;") and "while kill -0 88" in stops[0]
    assert stops[1] == "kill 1234; while kill -0 1234 2>/dev/null; do sleep 0.2; done"


def test_no_perfetto_running_stops_nothing():
    device = Shell("")
    EnergySession(device).cleared()
    assert device.calls == ["pidof perfetto tracebox || true"]


class ClosingFails(Energy):

    def window(self, _session, _folder, _captures):
        @contextlib.contextmanager
        def around():
            yield
            raise DeviceError("adb pull /data/misc/perfetto-traces/rails.pftrace: device offline")
        return around()


def test_a_rails_trace_that_does_not_come_back_is_one_recorded_line_and_joules_still_run(tmp_path):
    phone, problems = Phone(tmp_path, cases=("a",)), []
    hook = energy_hook.EnergyCapture(ClosingFails(phone), Session(phone, ()), {"measured"}, tmp_path, tmp_path, problems, None, True)
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), timed=True)
    measure_session.run_session(phone, plan, 1, [hook], lambda _r: tmp_path / "benchmark", problems)
    assert problems == ["energy_failed: adb pull /data/misc/perfetto-traces/rails.pftrace: device offline"]
    assert "joules" in phone.log


def test_an_abandoned_process_whose_window_fails_to_close_records_it_and_keeps_its_own_error(tmp_path):
    phone, problems = Phone(tmp_path, cases=("a",)), []
    hook = energy_hook.EnergyCapture(ClosingFails(phone), Session(phone, ()), {"measured"}, tmp_path, tmp_path, problems, None, True)
    hook.before_process(measure_session.Process(1, tmp_path / "p"))
    hook.abandon(None)
    assert problems == ["energy_failed: adb pull /data/misc/perfetto-traces/rails.pftrace: device offline"]
