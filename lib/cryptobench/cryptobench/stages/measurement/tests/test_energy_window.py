"""The energy hook around a device process: the window spans the device run, joules comes after it, a failed energy step costs only energy."""
import contextlib

from cryptobench.stages.measurement.energy import steps as energy_stage
from cryptobench.stages.measurement.energy.session import EnergySession
from cryptobench.stages.measurement.energy.sources.rails_source import RailsSource
from cryptobench.stages.measurement.energy.sources.runner import Host
from cryptobench.shared.errors.failures import EnergyError  # noqa: E402
from cryptobench.stages.measurement.session import measure as measure_session  # noqa: E402
from cryptobench.stages.measurement.session import energy_hook  # noqa: E402
from cryptobench.shared.device.adb import DeviceError  # noqa: E402
from fake_phone import Energy, listed, UNGATED, Phone  # noqa: E402
from cryptobench.stages.measurement.validation.expectation import Expectation
from cryptobench.shared.log.problems import kept_in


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
    hook = energy_hook.EnergyCapture(source, Session(phone, failing), captures, tmp_path, tmp_path, dry, timed)
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), timed=timed)
    with kept_in([] if problems is None else problems) as lines:
        measure_session.run_session(phone, plan, 1, [hook], lambda _r: tmp_path / "benchmark", lines)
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
    """perfetto pids as pidof prints them, the pids a kill leaves running; every shell, push and pull recorded."""

    def __init__(self, pids, kept=""):
        self.pids, self.kept, self.calls = pids, kept, []

    def shell(self, command):
        self.calls.append(command)
        if command.startswith("pidof"):
            return self.pids
        if command.startswith("[ -d /proc"):
            return self.kept
        return "  1234\n" if "--background-wait" in command else ""

    def run(self, *arguments):
        self.calls.append(" ".join(map(str, arguments)))

    def pull(self, remote, _local):
        self.calls.append(f"pull {remote}")


def kills(device):
    return [c for c in device.calls if c.startswith("kill")]


def test_stale_perfetto_sessions_are_stopped_and_every_running_host_session_kept(tmp_path):
    device = Shell("77 1234 88\n")
    session = EnergySession(device)
    config = tmp_path / "rails.pbtx"
    config.write_text("")
    with session.traced(config, "/remote"):
        device.calls.clear()
        session.cleared()
    assert kills(device)[0].startswith("kill 77 88;") and "while kill -0 88" in kills(device)[0]
    assert kills(device)[1] == "kill 1234; while kill -0 1234 2>/dev/null; do sleep 0.2; done"


def test_a_host_session_starting_stops_nothing_so_the_manafa_dry_pass_keeps_its_perfetto(tmp_path):
    device = Shell("77\n")
    config = tmp_path / "energy.pbtx"
    config.write_text("")
    with EnergySession(device).traced(config, "/remote/dry.pftrace"):
        pass
    assert kills(device) == ["kill 1234; while kill -0 1234 2>/dev/null; do sleep 0.2; done"]
    assert not any(c.startswith("pidof") for c in device.calls)


def test_the_rails_window_starts_its_session_at_once_and_removes_its_trace_from_the_device_after_the_pull(tmp_path):
    device = Shell("77\n")
    with RailsSource(None, 120).window(EnergySession(device), tmp_path, {"measured"}):
        pass
    assert not any(c.startswith(("pidof", "kill 77")) for c in device.calls)
    assert device.calls[-2:] == ["pull /data/misc/perfetto-traces/rails.pftrace", "rm -f /data/misc/perfetto-traces/rails.pftrace"]


def test_a_reading_stops_stale_sessions_first_and_removes_its_trace_after_the_pull(tmp_path):
    device = Shell("77\n")
    config = tmp_path / "idle.pbtx"
    config.write_text("")
    EnergySession(device).reading(config, tmp_path / "idle.pftrace")
    recorded = next(i for i, c in enumerate(device.calls) if "perfetto --txt" in c)
    assert device.calls[0].startswith("pidof") and device.calls[1].startswith("kill 77;") and recorded > 1
    assert device.calls[-2:] == ["pull /data/misc/perfetto-traces/idle.pftrace", "rm -f /data/misc/perfetto-traces/idle.pftrace"]


def test_the_busy_readings_spinners_end_by_themselves_a_margin_after_its_length(tmp_path):
    device = Shell("")
    config = tmp_path / "busy.pbtx"
    config.write_text("")
    EnergySession(device).reading(config, tmp_path / "busy.pftrace", busy=3)
    command = next(c for c in device.calls if "perfetto --txt" in c)
    assert "(end=$((SECONDS + 5)); while [ $SECONDS -lt $end ]; do :; done) &" in command and command.endswith("; kill $pids")


def test_a_stale_session_another_user_runs_is_one_notice_and_the_case_goes_on(tmp_path, capsys):
    device = Shell("77 91\n", kept="91\n")
    EnergySession(device).cleared()
    assert "stale_session_kept: perfetto 91" in capsys.readouterr().out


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
    hook = energy_hook.EnergyCapture(ClosingFails(phone), Session(phone, ()), {"measured"}, tmp_path, tmp_path, None, True)
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), timed=True)
    with kept_in(problems):
        measure_session.run_session(phone, plan, 1, [hook], lambda _r: tmp_path / "benchmark", problems)
    assert [line for line in problems if line.startswith("energy_failed")] == [
        "energy_failed: adb pull /data/misc/perfetto-traces/rails.pftrace: device offline"]
    assert "joules" in phone.log


def test_an_abandoned_process_whose_window_fails_to_close_records_it_and_keeps_its_own_error(tmp_path):
    phone, problems = Phone(tmp_path, cases=("a",)), []
    hook = energy_hook.EnergyCapture(ClosingFails(phone), Session(phone, ()), {"measured"}, tmp_path, tmp_path, None, True)
    with kept_in(problems):
        hook.before_process(measure_session.Process(1, tmp_path / "p"))
        hook.abandon(None)
    assert problems == ["energy_failed: adb pull /data/misc/perfetto-traces/rails.pftrace: device offline"]


class Perfetto(Phone):
    """A phone with a stale capture (77): pidof answers what runs, kill stops it, the background rails session is 4242."""

    def __init__(self, folder, kept=""):
        super().__init__(folder, cases=("a", "b"))
        self.alive, self.kept, self.shells = {"77"}, kept, []

    def shell(self, command):
        self.shells.append(command)
        if "--background-wait" in command:
            self.alive.add("4242")
            return "4242\n"
        if command.startswith("pidof"):
            return " ".join(sorted(self.alive))
        if command.startswith("kill "):
            self.alive -= set(command.split(";")[0].split()[1:])
            return ""
        if command.startswith("rm -f /media/*") and command.endswith("2>&1; true"):
            super().shell(command)
            return self.kept
        return super().shell(command)

    def instrument(self, test_class, *arguments, step="instrument"):
        self.shells.append(f"instrument {sorted(self.alive)}")
        return super().instrument(test_class, *arguments, step=step)


class Quiet(Host):
    def tool(self, *_arguments):
        pass


def rails_process(tmp_path, phone, timed=True, problems=None):
    problems = [] if problems is None else problems
    captures = {"measured"} if timed else {"dry"}
    hook = energy_hook.EnergyCapture(RailsSource(Quiet("py"), 120), EnergySession(phone), captures, tmp_path, tmp_path,
                                     lambda _into, guarded: None, timed)
    plan = measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), timed=timed)
    with kept_in(problems):
        return measure_session.run_session(phone, plan, 1, [hook], lambda _r: tmp_path / "benchmark", problems)


def test_the_process_clear_stops_the_stale_capture_before_its_files_go_and_before_the_rails_session_starts(tmp_path):
    phone = Perfetto(tmp_path)
    rails_process(tmp_path, phone)
    started = next(i for i, c in enumerate(phone.shells) if "--background-wait" in c)
    head = phone.shells[:started]
    assert [c.split()[0] for c in head if c.startswith(("pidof", "kill", "rm"))] == ["pidof", "kill", "rm"]
    assert head[-1].startswith("rm -f ") and head[-1].endswith("2>&1; true")


def test_the_rails_session_runs_through_every_case_and_nothing_of_the_clear_runs_inside_one(tmp_path):
    phone = Perfetto(tmp_path)
    rails_process(tmp_path, phone)
    assert [c for c in phone.shells if c.startswith("instrument")] == ["instrument ['4242']"] * 3
    assert [c.split(";")[0] for c in phone.shells if c.startswith("kill")] == ["kill 77", "kill 4242"]
    assert phone.shells.index(next(c for c in phone.shells if c.startswith("kill 4242"))) > max(
        i for i, c in enumerate(phone.shells) if c.startswith("instrument"))


def test_an_untimed_dry_process_clears_nothing_before_its_window_so_a_manafa_session_runs_on(tmp_path):
    phone = Perfetto(tmp_path)
    rails_process(tmp_path, phone, timed=False)
    assert not [c for c in phone.shells if c.startswith(("pidof", "kill", "rm -f /media"))]


def test_a_file_the_process_clear_cannot_remove_is_recorded_and_the_process_still_measures(tmp_path):
    phone, problems = Perfetto(tmp_path, kept="rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied\n"), []
    processes = rails_process(tmp_path, phone, problems=problems)
    assert [line for line in problems if not line.startswith("trace_not_pulled")] == [
        "output_kept: rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied"]
    assert processes[0].cases == ["a", "b"] and not processes[0].failures
