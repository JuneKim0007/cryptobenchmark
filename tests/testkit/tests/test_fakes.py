"""Each fake's knobs do what the kit says: the Phone, its Energy source, ScriptedShell, the model transport, the launch loop, the pipeline."""
import json
import os
import signal
import subprocess
import sys

import pytest
import yaml

from cryptobench.shared.device.adb import DeviceError, DeviceLost
from cryptobench.shared.paths import DeviceDirs
from cryptobench.stages.measurement.session import case_isolation
from testkit.fakes.device import CLOCKS, CUT, RESOLVED, Energy, Phone, ScriptedShell, converted, jetpack_case, listed_entry, prepared_entry
from testkit.fakes.pipeline import PIPELINE
from testkit.flows.launch_loop import launch_loop, pulled_file
from cryptobench.stages.measurement.session import failed as case_failed

THERMAL = "dumpsys thermalservice"


def launch(phone, case):
    return phone.instrument("CryptoBenchmark", case_isolation.CASE_ARGUMENT, case)


def planned(phone):
    """The phone after a case listing: the device plan a case launch reads is written."""
    phone.instrument("CryptoBenchmark", "-e", "log", "true")
    return phone


def test_thermal_is_read_in_turn_its_last_kept(tmp_path):
    readings = ["hot", None, "cool"]
    phone = Phone(tmp_path, thermal=readings)
    assert phone.shell(THERMAL) == "hot"
    with pytest.raises(DeviceError, match="Can't find service"):
        phone.shell(THERMAL)
    assert [phone.shell(THERMAL), phone.shell(THERMAL)] == ["cool", "cool"] and readings == ["hot", None, "cool"]


def outcomes(call, times=3):
    seen = []
    for _ in range(times):
        try:
            call()
            seen.append("ok")
        except KeyboardInterrupt:
            seen.append("stopped")
    return seen


def test_stop_at_interrupts_each_armed_point_once_and_stop_off_disarms(tmp_path):
    phone = Phone(tmp_path, stop_at={"launch": 2, "boot": 1})
    assert outcomes(phone.boot_id) == ["stopped", "ok", "ok"] and outcomes(lambda: launch(phone, "a")) == ["ok", "stopped", "ok"]
    phone = Phone(tmp_path, stop_at={"launch": 2})
    assert outcomes(lambda: launch(phone, "a"), 1) == ["ok"]
    phone.stop_off()
    assert outcomes(lambda: launch(phone, "a")) == ["ok"] * 3 and phone.launches == 3


LIST, WHOLE, CLEAR = (lambda phone: planned(phone)), (lambda phone: phone.instrument("CryptoBenchmark")), (
    lambda phone: phone.shell(f"rm -f {phone.files}/prepared.yaml {phone.files}/skipped.yaml"))
LAUNCH_B = lambda phone: launch(phone, "b")


def pushed(phone):
    """The host's kept plan, a and b prepared, pushed back."""
    kept = phone.root / "kept" / "prepared.yaml"
    kept.parent.mkdir(exist_ok=True)
    kept.write_text(yaml.safe_dump({"cases": [prepared_entry("a"), prepared_entry("b")]}))
    phone.push_files(kept)


# the device steps before case a's launch -> whether it ran, then each entry of prepared.yaml as DevicePlan left it (None: no file)
PLAN_ROWS = [
    ("a-fresh-device-holds-no-plan", [], False, None),
    ("a-listing-writes-every-case-unprepared", [LIST], True, {"a": "prepared", "b": "listed"}),
    ("a-process-without-a-case-argument-prepares-every-case", [WHOLE], True, {"a": "prepared", "b": "prepared"}),
    ("the-output-clear-removes-it", [LIST, CLEAR], False, None),
    ("a-listing-beside-a-plan-keeps-its-prepared-entries", [LIST, LAUNCH_B, LIST], True, {"a": "prepared", "b": "prepared"}),
    ("a-listing-after-the-clear-writes-every-case-unprepared", [LIST, LAUNCH_B, CLEAR, LIST], True, {"a": "prepared", "b": "listed"}),
    ("a-pushed-plan-is-the-device-s-and-a-launch-edits-only-its-own-entry", [CLEAR, pushed], True, {"a": "prepared", "b": "prepared"}),
]


@pytest.mark.parametrize("done, ran, plan", [row[1:] for row in PLAN_ROWS], ids=[row[0] for row in PLAN_ROWS])
def test_a_case_launch_prepares_its_entry_of_the_plan_a_listing_or_a_push_wrote(tmp_path, done, ran, plan):
    phone = Phone(tmp_path)
    for step in done:
        step(phone)
    assert launch(phone, "a").startswith("OK") == ran
    if plan is None:
        assert phone.plan is None
        with pytest.raises(DeviceError, match="prepared.yaml"):
            phone.pull(f"{phone.files}/prepared.yaml", tmp_path / "p.yaml")
        return
    phone.pull(f"{phone.files}/prepared.yaml", tmp_path / "p.yaml")
    entries = yaml.safe_load((tmp_path / "p.yaml").read_text())["cases"]
    assert {entry["id"]: "prepared" if RESOLVED in entry else "listed" for entry in entries} == plan


def test_conversion_drops_a_case_outside_the_plan_and_one_whose_entry_is_unprepared_as_jetpack_results_does(tmp_path):
    data, prepared = tmp_path / "benchmarkData.json", tmp_path / "prepared.yaml"
    data.write_text(json.dumps({"benchmarks": [jetpack_case(c) for c in ("a", "b", "c")]}))
    prepared.write_text(yaml.safe_dump({"cases": [prepared_entry("a"), listed_entry("b")]}))
    assert converted(data, prepared) == (["a"], ["not_converted: b: missing_field: resolvedParameters for b; prepared.yaml predates schemaVersion 2",
                                                 "not_in_plan: c"])


def test_lost_at_drops_inside_the_case_and_answers_after_its_polls(tmp_path):
    phone = planned(Phone(tmp_path, cases=("a", "b"), lost_at=("b", 2, 1)))
    assert launch(phone, "a").startswith("OK") and launch(phone, "b") == CUT
    with pytest.raises(DeviceLost):
        phone.shell("ls")
    assert [phone.state() for _ in range(3)] == ["", "", "device"] and phone.states == [2, 1, 0]
    assert launch(phone, "b").startswith("OK") and phone.log[-1] == "instrument CryptoBenchmark b"


def test_signal_is_raised_as_its_case_launches(tmp_path):
    seen = []
    before = signal.signal(signal.SIGTERM, lambda signum, _frame: seen.append(signum))
    try:
        phone = Phone(tmp_path, signal=("SIGTERM", "b"))
        launch(phone, "a")
        launch(phone, "b")
    finally:
        signal.signal(signal.SIGTERM, before)
    assert seen == [signal.SIGTERM]


def test_clock_fails_and_sdk_and_run_ns(tmp_path):
    phone = planned(Phone(tmp_path, clock_fails=DeviceError("adb shell: device offline"), sdk=26, run_ns=2e5))
    with pytest.raises(DeviceError, match="offline"):
        phone.shell(CLOCKS + "/x")
    assert phone.jetpack_trace == str(DeviceDirs(26).jetpack_trace)
    launch(phone, "a")
    phone.pulled(phone.data, tmp_path / "data.json", True)
    assert json.loads((tmp_path / "data.json").read_text())["benchmarks"][0]["metrics"]["timeNs"]["runs"] == [2e5]


def test_the_energy_knobs(tmp_path):
    phone = Phone(tmp_path, rails=False, idle_end=False, energy_fails={"joules": RuntimeError("boom"), "window": DeviceError("no session")})
    energy = Energy(phone)
    assert energy.preflight(None, tmp_path, None, lambda f: f()).read_text() == "railsResponsive: false\n"
    assert energy.idle_end(None, tmp_path, lambda f: f()) is False and "idle end" not in phone.log
    with pytest.raises(DeviceError, match="no session"):
        energy.window(None, tmp_path, ())
    with pytest.raises(RuntimeError, match="boom"):
        energy.joules(tmp_path / "x", tmp_path / "energy.json")
    assert phone.log[-1] == "joules" and json.loads((tmp_path / "energy.json").read_text()) == {"written": 1}


def test_a_window_that_fails_as_it_closes(tmp_path):
    phone = Phone(tmp_path, energy_fails={"close": DeviceError("pull refused")})
    with pytest.raises(DeviceError, match="pull refused"):
        with Energy(phone).window(None, tmp_path, ()):
            phone.log.append("inside")
    assert phone.log == ["window open", "inside", "window close"]


def test_scripted_shell_answers_by_prefix_and_records_every_call():
    shell = ScriptedShell({"pidof": "77\n", "rm -f": lambda command: command[-1], "cat": DeviceError("gone")})
    assert shell.shell("pidof traced") == "77\n" and shell.shell("rm -f /a/b") == "b" and shell.shell("ls") == ""
    with pytest.raises(DeviceError):
        shell.shell("cat x")
    shell.pull("/r", "l")
    assert shell.calls == ["pidof traced", "rm -f /a/b", "ls", "cat x", "pull /r"]
    ran = ScriptedShell(runs={"shell getprop": "1\n", "shell cat": (1, ""), "shell id": lambda command: (0, command)})
    assert [(r.returncode, r.stdout) for r in (ran.run("shell", "getprop x"), ran.run("shell", "cat y"), ran.run("shell", "id"), ran.run("x"))] == [
        (0, "1\n"), (1, ""), (0, "shell id"), (0, "")]


def test_the_transport_raises_at_the_calls_named():
    from perfrepair.ai.runtime.agent import AgentRefused
    from perfrepair.ai.runtime.gateway.claude_cli import ClaudeCliError
    from testkit.fakes.transport import transport
    scripted = transport([{"label": "a"}, {"label": "b"}], refuse_at=(2,), limit_at=(3,), crash_at=(4,))
    answer = scripted.answer
    assert answer(None, 1, 1) == {"label": "a"}
    for error in (AgentRefused, ClaudeCliError, RuntimeError):
        with pytest.raises(error):
            answer(None, 1, 1)
    assert answer(None, 1, 1) == {"label": "b"}


def test_the_transport_reports_the_fields_it_is_given():
    from perfrepair.dto.prompt import SystemPrompt, TaskPrompt
    from testkit.fakes.transport import transport
    conversation = transport({"label": "a"}, reported={"model": "m", "usage": {"input": 3}}).start(SystemPrompt("t", "S"), {})
    reply = conversation.ask(TaskPrompt("t", "x", "i"))
    assert (reply.text, reply.model, reply.usage) == ('{"label": "a"}', "m", {"input": 3})


def test_the_launch_loop_runs_a_good_launch_once(tmp_path, monkeypatch):
    def pulled(path):
        path.write_text(json.dumps({"benchmarks": [{"name": "measure[a]", "repeatIterations": 70_000, "warmupIterations": 1,
                                                    "metrics": {"timeNs": {"runs": [1e6] * 3}}}]}))
    run = launch_loop(monkeypatch, tmp_path / "unit", [pulled], retries=2)
    assert run.outcome is None and len(run.asked) == 1 and run.process.relaunched == []


def test_pulled_file_writes_one_benchmark(tmp_path):
    path = pulled_file(tmp_path / "x/a.json", name="measure[b]", repeat=5, runs=(1.0, 2.0), warmup=7)
    assert json.loads(path.read_text()) == {"benchmarks": [{"name": "measure[b]", "repeatIterations": 5, "warmupIterations": 7,
                                                            "metrics": {"timeNs": {"runs": [1.0, 2.0]}}}]}


def crashed(_path):
    return case_failed.failure("a", "crash", case_failed.CRASH, "Process crashed.")


@pytest.mark.parametrize("retried, outcome", [(True, "case_failed: a: crash: Process crashed."), (False, AttributeError)],
                         ids=["retried-the-failure-is-the-outcome", "unasked-the-plan-has-no-skip-record-read"])
def test_an_attempt_that_returns_a_failure(tmp_path, monkeypatch, retried, outcome):
    if not retried:
        with pytest.raises(outcome, match="refused|reconnect"):
            launch_loop(monkeypatch, tmp_path / "unit", [crashed, crashed], retries=1)
        return
    run = launch_loop(monkeypatch, tmp_path / "unit", [crashed, crashed], retries=1, retried=True)
    assert (run.outcome.line, len(run.asked), [r["code"] for r in run.process.relaunched]) == (outcome, 2, ["crash"])


@pytest.mark.process
@pytest.mark.parametrize("env, code, line", [({"FAKE_HARNESS": "h1"}, 0, '"harness": "h1"'), ({"FAKE_BARE": "1"}, 2, "")],
                         ids=["identify", "bare-has-no-identify"])
def test_the_fake_pipeline_answers_identify_by_its_knobs(env, code, line):
    done = subprocess.run([sys.executable, str(PIPELINE), "--identify"], capture_output=True, text=True, env={**os.environ, **env})
    assert done.returncode == code and line in done.stdout


def test_fake_gradle_answers_by_main_class_and_records_each_call(monkeypatch):
    from cryptobench.shared.device import gradle_runner
    from testkit.fakes.gradle import fake_gradle
    calls = fake_gradle(monkeypatch, ProbeKt=lambda arguments: [arguments], CheckConfigKt=lambda _a: ["- {}"])
    assert gradle_runner.run("a b", False, main_class="ProbeKt") == ["a b"] and gradle_runner.output_of("g.yaml", "CheckConfigKt") == ["- {}"]
    with pytest.raises(AssertionError, match="BenchKt: no fake answer"):
        gradle_runner.run("x", False, main_class="BenchKt")
    assert calls == [("ProbeKt", "a b"), ("CheckConfigKt", "g.yaml"), ("BenchKt", "x")]


def test_fake_gradle_hands_run_its_failed_callback(monkeypatch):
    from cryptobench.shared.device import gradle_runner
    from testkit.fakes.gradle import fake_gradle
    said = []
    fake_gradle(monkeypatch, ConvertKt=lambda _arguments, failed: failed("nothing_converted: x") or [])
    assert gradle_runner.run("a", False, main_class="ConvertKt", failed=said.append) == [] and said == ["nothing_converted: x"]
