"""A --harness run on a fake phone: the scope check in its own process, its verdicts in the plan, and nothing timed."""
import contextlib, io, pathlib, types

import pytest
import yaml

from cryptobench.stages.verification import harness  # noqa: E402
from cryptobench.stages.discovery.probe.files import Discovered  # noqa: E402
from testkit.fakes.device import Phone  # noqa: E402
from cryptobench.shared.device.reconnect import Off  # noqa: E402
from failure import reported  # noqa: E402


def test_the_scope_check_is_its_own_process(tmp_path):
    phone = Phone(tmp_path)
    interop = harness.scoped_interop(phone, Off(), tmp_path / "scoped")
    assert phone.log == ["clear", "instrument ScopedInterop", "pull scoped-interop.yaml"] and interop.name == "scoped-interop.yaml"


def test_a_harness_run_writes_the_verdicts_into_the_plan_and_times_nothing(tmp_path, monkeypatch):
    phone, scoped = Phone(tmp_path), tmp_path / "scoped"
    scoped.mkdir()
    plan = scoped / "scoped-plan.yaml"
    plan.write_text(yaml.safe_dump({"scopes": [{"id": "a", "status": "compiled", "interop": {"check": "same_output"}}]}))
    capture = tmp_path / "capture"
    discovered = lambda *_arguments: Discovered(tmp_path, tmp_path / "effective", capture, tmp_path / "trial", {})
    monkeypatch.setattr(harness, "require_harness_device", lambda *_arguments: None)
    pushed = []
    monkeypatch.setattr(harness, "push", lambda _device, files: pushed.extend(files))
    monkeypatch.setattr(phone, "pull", lambda _remote, local: pathlib.Path(local).write_text('"a": {interop: passed, check: same_output}\n'))
    files = harness.check_scopes(types.SimpleNamespace(harness=str(tmp_path / "harness.yaml"), reconnect_wait_minutes=None, reconnect_poll_seconds=None,
                                                       suppress_errors=""), None, phone, tmp_path, scoped, plan, [], discovered)
    assert capture in pushed and phone.ran == [] and files["scopedPlan"] == plan
    record = yaml.safe_load(plan.read_text())["scopes"][0]
    assert (record["status"], record["interop"]["result"]) == ("checked", "passed")


class PushedTwice(Off):
    """The plan push retried once, as after a USB drop."""
    def retried(self, call, what):
        if what == "the plan push":
            call()
        return call()


def test_a_retried_push_warns_of_suppressed_errors_once(tmp_path, monkeypatch, capsys):
    phone, scoped = Phone(tmp_path), tmp_path / "scoped"
    scoped.mkdir()
    plan = scoped / "scoped-plan.yaml"
    plan.write_text(yaml.safe_dump({"scopes": [{"id": "a", "status": "compiled", "interop": {"check": "same_output"}}]}))
    discovered = lambda *_arguments: Discovered(tmp_path, tmp_path / "effective", tmp_path / "capture", tmp_path / "trial", {})
    monkeypatch.setattr(harness, "require_harness_device", lambda *_arguments: None)
    monkeypatch.setattr(harness, "push", lambda _device, _files: None)
    monkeypatch.setattr(harness.reconnect.Reconnect, "of", lambda *_arguments: PushedTwice())
    monkeypatch.setattr(phone, "pull", lambda _remote, local: pathlib.Path(local).write_text('"a": {interop: passed, check: same_output}\n'))
    harness.check_scopes(types.SimpleNamespace(harness=str(tmp_path / "harness.yaml"), suppress_errors="EMULATOR"), None, phone, tmp_path, scoped, plan, [],
                         discovered)
    assert [line for line in capsys.readouterr().out.splitlines() if "suppressErrors" in line] == [
        "warning: errors_suppressed: suppressErrors EMULATOR: these numbers are not comparable to an unsuppressed run"]


def test_a_failed_generate_leaves_the_plan_its_failure_line_names(tmp_path, monkeypatch):
    def generate(_harness, _root, out):
        out.mkdir(parents=True, exist_ok=True)
        (out / "scoped-plan.yaml").write_text("scopes: []\n")
        return out / "scoped-plan.yaml", []
    monkeypatch.setattr(harness.scope_generate, "generate", generate)
    monkeypatch.setattr(harness.scope_generate, "clean", lambda _root: None)
    results, stream = tmp_path / "checked", io.StringIO()
    with pytest.raises(SystemExit) as stopped, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        harness.harness_run(types.SimpleNamespace(harness=str(tmp_path / "harness.yaml")), None, None, results, [], None, reported)
    assert stopped.value.code == 1
    lines = [line for line in stream.getvalue().splitlines() if line.startswith(("error:", "kept:"))]
    assert [line.split(":")[0] for line in lines] == ["error", "kept"]
    named = lines[0].split("see ")[-1].strip()
    assert named == str(results / harness.paths.SCOPED_PLAN_FAILED) and pathlib.Path(named).read_text() == "scopes: []\n"
    assert not (results / "scoped").exists()
