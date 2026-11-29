"""exit_line through the real logged(): one coded line and its class's exit; SystemExit passes untouched; a signal is 128 + its number."""
import signal, subprocess, sys

import pytest
import yaml

import failure
import pipeline
from cryptobench.shared.device.adb import DeviceError
from cryptobench.shared.device.timeouts import StepTimeout
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.stop.child import Interrupted
from cryptobench.shared.stop.exit_line import exit_line


def line_of(error, capsys):
    """The failure line exit_line prints for error, without its level label."""
    capsys.readouterr()
    exit_line(error)
    return capsys.readouterr().err.removeprefix("error: ").rstrip("\n")


def ended(monkeypatch, capsys, raised):
    """(exit, stderr) of `python pipeline.py` whose main raises raised."""
    def main():
        raise raised
    monkeypatch.setattr(pipeline, "main", main)
    monkeypatch.setattr(sys, "argv", ["pipeline.py"])
    with pytest.raises(SystemExit) as stopped:
        pipeline.logged()
    return stopped.value.code, capsys.readouterr().err


@pytest.mark.parametrize("error, line", [
    (DeviceError("no_device: x"), "no_device: x"),
    (StepTimeout("timeout: adb ran past 1 s: adb"), "timeout: adb ran past 1 s: adb"),
    (subprocess.CalledProcessError(2, ["python3", "analyze.py"]), "subprocess_failed: python3 analyze.py exited 2"),
    (KeyError("files"), "bug: KeyError: 'files'"),
    (yaml.YAMLError("bad\nyaml"), "bug: YAMLError: bad yaml"),
])
def test_an_error_the_run_did_not_survive_is_one_line(error, line, capsys):
    assert line_of(error, capsys) == line


def test_an_unknown_failure_is_one_bug_line_cut_at_500_characters(capsys):
    assert line_of(RuntimeError("y" * 600 + "\nz"), capsys) == "bug: RuntimeError: " + ("y" * 600 + " z")[:500]


@pytest.mark.parametrize("raised, code", [
    (CommandError("nothing_measured: x"), 1), (InputError("unreadable_yaml: g.yaml: bad"), 65), (InputError("missing_file: g.yaml"), 66),
    (DeviceError("no_device: x"), 69), (KeyError("files"), 70), (CommandError("device_busy: x"), 75), (InputError("unknown_keys: x"), 78),
    (subprocess.CalledProcessError(3, ["x"]), 1),
])
def test_each_class_exits_with_its_number_through_logged(monkeypatch, capsys, raised, code):
    exit_code, err = ended(monkeypatch, capsys, raised)
    assert exit_code == code and len(err.splitlines()) == 1 and err.startswith("error: ")


@pytest.mark.parametrize("signum, code", [(signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)])
def test_a_signal_is_one_interrupted_line_and_128_plus_its_number(monkeypatch, capsys, signum, code):
    exit_code, err = ended(monkeypatch, capsys, Interrupted(signum))
    assert exit_code == code
    assert err.startswith(f"error: interrupted: stopped by {signal.Signals(signum).name}; next: ") and len(err.splitlines()) == 1


def test_a_bare_keyboard_interrupt_is_sigint(monkeypatch, capsys):
    assert ended(monkeypatch, capsys, KeyboardInterrupt())[0] == 130


def test_a_coded_fail_exits_once_with_its_code_and_no_bug_line(monkeypatch, capsys):
    def main():
        failure.fail("device_lost: gone")
    monkeypatch.setattr(pipeline, "main", main)
    with pytest.raises(SystemExit) as stopped:
        pipeline.logged()
    assert stopped.value.code == 69 and capsys.readouterr().err == "error: device_lost: gone\n"


def test_a_parser_exit_passes_through_untouched(monkeypatch, capsys):
    exit_code, err = ended(monkeypatch, capsys, SystemExit(2))
    assert exit_code == 2 and "bug" not in err
