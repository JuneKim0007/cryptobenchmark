"""exit_line through the real logged(): one coded line and its class's exit; SystemExit passes untouched; a signal is 128 + its number."""
import signal, subprocess, sys, urllib.error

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
    """(exit, stderr) of `python pipeline.py` whose main raises raised, or calls it."""
    def main():
        if not isinstance(raised, BaseException):
            raised()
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


@pytest.mark.parametrize("raised, code, printed", [
    (CommandError("nothing_measured: x"), 1, None), (InputError("unreadable_yaml: g.yaml: bad"), 65, None), (InputError("missing_file: g.yaml"), 66, None),
    (DeviceError("no_device: x"), 69, None), (KeyError("files"), 70, None), (CommandError("device_busy: x"), 75, None), (InputError("unknown_keys: x"), 78, None),
    (subprocess.CalledProcessError(3, ["x"]), 1, None),
    (urllib.error.HTTPError("http://x", 500, "down", None, None), 70, None),
    (lambda: failure.fail("device_lost: gone"), 69, "error: device_lost: gone\n"),
    (SystemExit(2), 2, ""),
], ids=["failed", "data", "no-input", "device", "bug", "busy", "config", "child", "http-status-is-no-code", "coded-fail-once", "parser-exit-untouched"])
def test_each_class_exits_with_its_number_through_logged(monkeypatch, capsys, raised, code, printed):
    exit_code, err = ended(monkeypatch, capsys, raised)
    assert exit_code == code and (err == printed if printed is not None else len(err.splitlines()) == 1 and err.startswith("error: "))


@pytest.mark.parametrize("raised, name, code", [
    (Interrupted(signal.SIGINT), "SIGINT", 130), (Interrupted(signal.SIGTERM), "SIGTERM", 143), (Interrupted(signal.SIGHUP), "SIGHUP", 129),
    (KeyboardInterrupt(), "SIGINT", 130),
], ids=["sigint", "sigterm", "sighup", "bare-keyboard-interrupt"])
def test_a_signal_is_one_interrupted_line_and_128_plus_its_number(monkeypatch, capsys, raised, name, code):
    exit_code, err = ended(monkeypatch, capsys, raised)
    assert exit_code == code
    assert err.startswith(f"error: interrupted: stopped by {name}; next: ") and len(err.splitlines()) == 1
