"""The energy hook around a device process: the window spans the device run, joules comes after it, a failed energy step costs only
energy; the perfetto sessions a window, a reading and a process clear start and stop."""
import contextlib, json, types

import pytest
import yaml

from cryptobench.shared import paths

from cryptobench.shared.device.adb import DeviceError
from cryptobench.shared.errors.failures import EnergyError
from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement.energy.session import EnergySession
from cryptobench.stages.measurement.energy.sources.rails_source import RailsSource
from cryptobench.stages.measurement.energy.sources.runner import Host
from cryptobench.stages.measurement.session import energy_hook
from cryptobench.stages.measurement.session import measure as measure_session
from cryptobench.stages.measurement.validation.expectation import Expectation
from testkit.fakes.device import UNGATED, Energy, Phone, ScriptedShell, listed


class Session:
    """The energy session's per-case pull and stale clear, each failing when named in failing."""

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


def plan(tmp_path, timed):
    return measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None), timed=timed)


CLOSE = DeviceError("adb pull /data/misc/perfetto-traces/rails.pftrace: device offline")
SHOWN = ("window open", "window close", "joules", "pull traces", "clear stale")


# (captures, timed, the fake session's failing steps, energy_fails, the process run or abandoned) -> device steps, problems
@pytest.mark.parametrize("captures, timed, failing, fails, abandoned, steps, problems", [
    ({"measured", "dry"}, True, (), {}, False, ["window open", "clear stale", "instrument CryptoBenchmark a", "pull traces", "pull traces",
                                                "dry guarded=True", "window close", "joules"], []),
    ({"dry"}, False, (), {}, False, ["window open", "dry guarded=False", "window close", "joules"], []),
    ({"measured"}, True, ("pull", "clear"), {"joules": EnergyError("apps/benchmark-runner/energy/energy.py: boom")}, False,
     ["window open", "clear stale", "instrument CryptoBenchmark a", "pull traces", "pull traces", "window close", "joules"], 4),
    ({"measured"}, True, (), {"close": CLOSE}, False, None, [f"energy_failed: {CLOSE}"]),
    ({"measured"}, True, (), {"close": CLOSE}, True, None, [f"energy_failed: {CLOSE}"]),
], ids=["measured-and-dry-inside-the-window-joules-after", "dry-only-untimed-its-dry-pass-is-the-measurement",
        "each-failed-energy-step-one-recorded-line", "a-rails-trace-not-back-is-one-line-and-joules-still-run",
        "an-abandoned-process-whose-window-fails-to-close-keeps-its-own-error"])
def test_the_capture_hook(tmp_path, captures, timed, failing, fails, abandoned, steps, problems):
    phone, found = Phone(tmp_path, cases=("a",), energy_fails=fails), []
    dry = lambda _into, guarded: phone.log.append(f"dry guarded={guarded}")
    hook = energy_hook.EnergyCapture(Energy(phone), Session(phone, failing), captures, tmp_path, tmp_path, dry, timed)
    with kept_in(found) as lines:
        if abandoned:
            hook.before_process(measure_session.Process(1, tmp_path / "p"))
            hook.abandon(None)
        else:
            measure_session.run_session(phone, plan(tmp_path, timed), 1, [hook], lambda _r: tmp_path / "benchmark", lines)
    if steps is not None:
        assert [line for line in phone.log if line in SHOWN or line.startswith(("dry", "instrument"))] == steps
    if isinstance(problems, int):
        assert len(found) == problems and all(line.startswith("energy_failed: ") for line in found)
    else:
        assert found == problems
    assert abandoned or not fails.get("close") or "joules" in phone.log


def config(tmp_path, name):
    (tmp_path / name).write_text("")
    return tmp_path / name


def stale_cleared_inside_a_session(session, device, tmp_path):
    with session.traced(config(tmp_path, "rails.pbtx"), "/remote"):
        device.calls.clear()
        session.cleared()


def host_session(session, _device, tmp_path):
    with session.traced(config(tmp_path, "energy.pbtx"), "/remote/dry.pftrace"):
        pass


def rails_window(session, _device, tmp_path):
    with RailsSource(None, 120).window(session, tmp_path, {"measured"}, paths.Measurement(tmp_path).rails_trace):
        pass


def wait(pid):
    return f"while kill -0 {pid} 2>/dev/null; do sleep 0.2; done"


PIDOF = "pidof perfetto tracebox || true"
IDLE = ["pull /data/misc/perfetto-traces/idle.pftrace", "rm -f /data/misc/perfetto-traces/idle.pftrace"]


# (perfetto pids pidof prints, pids a kill leaves running, what the session does) -> its shell calls
@pytest.mark.parametrize("pids, kept, act, expect", [
    ("77 1234 88\n", "", stale_cleared_inside_a_session, {"kills": [f"kill 77 88; {wait(77)}; {wait(88)}", f"kill 1234; {wait(1234)}"]}),
    ("77\n", "", host_session, {"kills": [f"kill 1234; {wait(1234)}"], "absent": ("pidof",)}),
    ("77\n", "", rails_window, {"absent": ("pidof", "kill 77"), "tail": ["pull /data/misc/perfetto-traces/rails.pftrace",
                                                                        "rm -f /data/misc/perfetto-traces/rails.pftrace"]}),
    ("77\n", "", lambda s, _d, t: s.reading(config(t, "idle.pbtx"), t / "idle.pftrace"),
     {"head": [PIDOF, f"kill 77; {wait(77)}"], "recorded_after": 1, "tail": IDLE}),
    ("", "", lambda s, _d, t: s.reading(config(t, "busy.pbtx"), t / "busy.pftrace", busy=3),
     {"recorded_has": "(end=$((SECONDS + 5)); while [ $SECONDS -lt $end ]; do :; done) &", "recorded_ends": "; kill $pids"}),
    ("77 91\n", "91\n", lambda s, _d, _t: s.cleared(), {"out": "stale_session_kept: perfetto 91"}),
    ("", "", lambda s, _d, _t: s.cleared(), {"calls": [PIDOF]}),
], ids=["stale-stopped-every-host-session-kept", "a-host-session-starting-stops-nothing", "the-rails-window-starts-at-once-and-removes-its-trace",
        "a-reading-stops-stale-first-and-removes-its-trace", "the-busy-spinners-end-by-themselves", "a-stale-session-another-user-runs-one-notice",
        "nothing-running-stops-nothing"])
def test_the_perfetto_sessions(tmp_path, capsys, pids, kept, act, expect):
    device = ScriptedShell({"pidof": pids, "[ -d /proc": kept, "cat ": lambda c: "  1234\n" if "--background-wait" in c else ""})
    act(EnergySession(device), device, tmp_path)
    calls, out = device.calls, capsys.readouterr().out
    recorded = next((i for i, c in enumerate(calls) if "perfetto --txt" in c), None)
    checks = {
        "kills": lambda: [c for c in calls if c.startswith("kill")], "absent": lambda: tuple(p for p in expect["absent"] if any(c.startswith(p) for c in calls)),
        "tail": lambda: calls[-2:], "head": lambda: calls[:2], "recorded_after": lambda: min(recorded, 1),
        "recorded_has": lambda: expect["recorded_has"] if expect["recorded_has"] in calls[recorded] else calls[recorded],
        "recorded_ends": lambda: calls[recorded][-len(expect["recorded_ends"]):], "out": lambda: expect["out"] if expect["out"] in out else out,
        "calls": lambda: calls,
    }
    assert {key: checks[key]() for key in expect} == {**expect, **({"absent": ()} if "absent" in expect else {})}
    assert "recorded_after" not in expect or recorded > 1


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


KEPT = "rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied\n"


# (timed, what the clear cannot remove) -> the phone's shell calls and the processes
@pytest.mark.parametrize("timed, kept, expect", [
    (True, "", {"head": ["pidof", "kill", "rm"], "last_before": True}),
    (True, "", {"instrumented": ["instrument ['4242']"] * 3, "kills": ["kill 77", "kill 4242"], "rails_stopped_after_the_cases": True}),
    (False, "", {"cleared": []}),
    (True, KEPT, {"problems": [f"output_kept: {KEPT.strip()}"], "cases": ["a", "b"], "failures": []}),
], ids=["the-clear-stops-the-stale-capture-before-its-files-and-the-rails-session", "the-rails-session-runs-through-every-case",
        "an-untimed-dry-process-clears-nothing", "a-file-the-clear-cannot-remove-is-recorded-the-process-measures"])
def test_the_rails_process(tmp_path, timed, kept, expect):
    phone, problems = Perfetto(tmp_path, kept), []
    hook = energy_hook.EnergyCapture(RailsSource(Quiet("py"), 120), EnergySession(phone), {"measured"} if timed else {"dry"}, tmp_path, tmp_path,
                                     lambda _into, guarded: None, timed)
    with kept_in(problems):
        processes = measure_session.run_session(phone, plan(tmp_path, timed), 1, [hook], lambda _r: tmp_path / "benchmark", problems)
    shells = phone.shells
    head = shells[:next((i for i, c in enumerate(shells) if "--background-wait" in c), 0)]
    checks = {
        "head": lambda: [c.split()[0] for c in head if c.startswith(("pidof", "kill", "rm"))],
        "last_before": lambda: head[-1].startswith("rm -f ") and head[-1].endswith("2>&1; true"),
        "instrumented": lambda: [c for c in shells if c.startswith("instrument")],
        "kills": lambda: [c.split(";")[0] for c in shells if c.startswith("kill")],
        "rails_stopped_after_the_cases": lambda: shells.index(next(c for c in shells if c.startswith("kill 4242"))) > max(
            i for i, c in enumerate(shells) if c.startswith("instrument")),
        "cleared": lambda: [c for c in shells if c.startswith(("pidof", "kill", "rm -f /media"))],
        "problems": lambda: problems, "cases": lambda: processes[0].cases, "failures": lambda: processes[0].failures,
    }
    assert {key: checks[key]() for key in expect} == expect


START, END = {"idleBaseline": "idle_start_only"}, {"idleBaseline": "interpolated"}
OLD, NEW = {"capture": "measured", "by": 1}, {"capture": "measured", "by": 2}
DRY_OLD, DRY_NEW = {"capture": "dry", "by": 1}, {"capture": "dry", "by": 2}
# (an earlier run's energy.json, this run's, the cases this run launched in the folder) -> the folder's energy.json
MERGED = [
    ("launched-cases-take-this-run-s-the-others-keep-theirs", START | {"cases": {"a": OLD, "b": OLD}}, START | {"cases": {"a": NEW}}, {"a"},
     START | {"cases": {"a": NEW, "b": OLD}}),
    ("kept-entries-on-another-idle-label-make-the-file-mixed", START | {"cases": {"a": OLD, "b": OLD}}, END | {"cases": {"a": NEW}}, {"a"},
     {"idleBaseline": "mixed", "cases": {"a": NEW, "b": OLD}}),
    ("every-case-launched-again-is-this-run-s-alone", START | {"cases": {"a": OLD}}, END | {"cases": {"a": NEW}}, {"a"}, END | {"cases": {"a": NEW}}),
    ("a-dry-entry-is-this-run-s-dry-pass-never-the-earlier", END | {"cases": {"a": OLD, "d": DRY_OLD}}, END | {"cases": {"a": NEW, "d": DRY_NEW}},
     {"a"}, END | {"cases": {"a": NEW, "d": DRY_NEW}}),
]


@pytest.mark.parametrize("earlier, now, launched, expect", [row[1:] for row in MERGED], ids=[row[0] for row in MERGED])
def test_a_run_measured_again_keeps_the_energy_of_the_cases_it_did_not_launch(tmp_path, earlier, now, launched, expect):
    (tmp_path / "energy.json").write_text(json.dumps(earlier))
    process = measure_session.Process(1, tmp_path, redo=dict.fromkeys(launched, []))
    assert energy_hook.merged(*energy_hook.inherited(process, tmp_path / "energy.json"), now) == expect


class Joules:
    """A source whose energy.json holds each launched case over the rails sessions it is given and each dry case of energy-dry.yaml."""

    def window(self, _session, _into, _captures, rails):
        rails.parent.mkdir(parents=True, exist_ok=True)
        rails.write_text("rails")
        return contextlib.nullcontext()

    def joules(self, _captures, _capability, _preparation, data, _traces, energy_dry, _min_window, out, rails=()):
        names = [benchmark["name"] for benchmark in json.loads(data.read_text())["benchmarks"]]
        dry = yaml.safe_load(energy_dry.read_text()) if energy_dry.is_file() else {}
        out.write_text(json.dumps(END | {"cases": {**{name: {"capture": "measured", "rails": [path.name for path in rails]} for name in names},
                                                   **{case: {"capture": "dry", "by": by} for case, by in dry.items()}}}))


def test_a_dry_and_measured_run_measured_again_takes_its_new_dry_pass_and_keeps_the_other_measured_cases(tmp_path):
    into, at = tmp_path / "process-1", paths.Measurement(tmp_path / "process-1")
    at.cases.mkdir(parents=True), at.traces.mkdir()
    at.case("a").write_text(json.dumps({"benchmarks": [{"name": "a", "profilerOutputs": [{"filename": "a-1.perfetto-trace"}]}]}))
    (at.traces / "a-1.perfetto-trace").write_text("old"), at.rails_trace.write_text("old")
    at.energy.write_text(json.dumps(START | {"cases": {"a": OLD, "b": OLD, "d": DRY_OLD}}))
    dry = lambda folder, guarded: paths.Measurement(folder).energy_dry.write_text(yaml.safe_dump({"d": 2}))
    phone = types.SimpleNamespace(log=[])
    hook = energy_hook.EnergyCapture(Joules(), Session(phone, ()), {"measured", "dry"}, tmp_path, tmp_path, dry, True)
    process = measure_session.Process(1, into, cases=["a"], redo={"a": []})
    hook.before_process(process)
    assert not (at.traces / "a-1.perfetto-trace").exists() and at.rails_trace.is_file()
    hook.before_case(process, "a"), hook.after_case(process, "a", None), hook.after_process(process)
    assert json.loads(at.energy.read_text()) == {"idleBaseline": "mixed", "cases": {
        "a": {"capture": "measured", "rails": ["rails-2.pftrace"]}, "b": OLD, "d": {"capture": "dry", "by": 2}}}
    assert process.judged == {"a": OLD, "d": DRY_OLD}


@pytest.mark.parametrize("held, expect", [((), "rails.pftrace"), (("rails.pftrace",), "rails-2.pftrace"),
                                          (("rails.pftrace", "rails-2.pftrace"), "rails-3.pftrace"),
                                          (("rails.pftrace", "rails-3.pftrace"), "rails-4.pftrace")],
                         ids=["the-first-session-is-rails", "the-second-is-rails-2", "each-next-numbers-on",
                              "a-gap-numbers-past-the-highest"])
def test_each_rails_session_of_a_folder_has_its_own_file(tmp_path, held, expect):
    at = paths.Measurement(tmp_path)
    at.traces.mkdir()
    for name in held:
        (at.traces / name).write_text("")
    assert at.next_rails_trace().name == expect
