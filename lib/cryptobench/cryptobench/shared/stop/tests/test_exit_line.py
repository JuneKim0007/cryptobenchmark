"""exit_line: the one failure line a command ends with and its exit; a coded failure is its own line, a signal 128 + its number."""
import signal
import subprocess
import urllib.error
from pathlib import Path

import pytest
import yaml

from cryptobench.shared.device.adb import DeviceError
from cryptobench.shared.device.timeouts import StepTimeout
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.settings.bundled import BundledError
from cryptobench.shared.stop.interrupt import Interrupted
from cryptobench.shared.stop.ending import ending_of
from cryptobench.shared.stop.exit_line import exit_line
from testkit.coded import coded_classes

LIB = Path(__file__).resolve().parents[3]
NEXT = codes()["interrupted"]["next"]
SPACED = "some_code: a  spaced   message"
LONG = "device_failed: " + "x" * 600 + "\nsecond line"


def signalled(signum):
    return pytest.param(Interrupted(signum), f"interrupted: stopped by {signum.name}; next: {NEXT}", 128 + signum, id=signum.name)


@pytest.mark.parametrize("error, line, exit", [
    pytest.param(DeviceError("no_device: x"), "no_device: x", 69, id="device"),
    pytest.param(StepTimeout("timeout: adb ran past 1 s: adb"), "timeout: adb ran past 1 s: adb", 75, id="timeout"),
    pytest.param(subprocess.CalledProcessError(2, ["python3", "analyze.py"]), "subprocess_failed: python3 analyze.py exited 2", 1, id="subprocess"),
    pytest.param(KeyError("files"), "bug: KeyError: 'files'", 70, id="keyerror"),
    pytest.param(yaml.YAMLError("bad\nyaml"), "bug: YAMLError: bad yaml", 70, id="yamlerror"),
    pytest.param(RuntimeError("y" * 600 + "\nz"), "bug: RuntimeError: " + ("y" * 600 + " z")[:500], 70, id="runtime-cut-at-500"),
    *[pytest.param(known(SPACED), SPACED, 1, id=f"coded-{known.__name__}") for known in coded_classes(LIB)],
    pytest.param(BundledError("wrong_type: g.yaml: providers.bundled, expected a list"), "wrong_type: g.yaml: providers.bundled, expected a list", 78,
                 id="bundled-input-error"),
    pytest.param(DeviceError(LONG), LONG, 1, id="keeps-line-breaks-and-length"),
    pytest.param(CommandError("nothing_measured: x"), "nothing_measured: x", 1, id="class-failed"),
    pytest.param(InputError("unreadable_yaml: g.yaml: bad"), "unreadable_yaml: g.yaml: bad", 65, id="class-data"),
    pytest.param(InputError("missing_file: g.yaml"), "missing_file: g.yaml", 66, id="class-no-input"),
    pytest.param(CommandError("device_busy: x"), "device_busy: x", 75, id="class-busy"),
    pytest.param(InputError("unknown_keys: x"), "unknown_keys: x", 78, id="class-config"),
    pytest.param(urllib.error.HTTPError("http://x", 500, "down", None, None), "bug: HTTPError: HTTP Error 500: down", 70,
                 id="http-status-is-no-code"),
    signalled(signal.SIGINT), signalled(signal.SIGTERM), signalled(signal.SIGHUP),
    pytest.param(KeyboardInterrupt(), f"interrupted: stopped by SIGINT; next: {NEXT}", 130, id="bare-keyboard-interrupt"),
])
def test_exit_line(error, line, exit, capsys):
    assert exit_line(error) == exit
    assert capsys.readouterr() == ("", f"error: {line}\n")


@pytest.mark.parametrize("error, code, value_error", [(DeviceError("no_device: x"), "no_device", False), (DeviceError("adb exited 1"), None, False),
                                                      (BundledError("wrong_type: g.yaml: x"), "wrong_type", True)],
                         ids=["leading-code", "prose", "bundled-is-an-input-value-error"])
def test_code_carried(error, code, value_error):
    assert error.code == code and isinstance(error, ValueError) == value_error


class Carried(Exception):
    """A failure whose own code differs from the word its message starts with."""
    code = "missing_file"


# id, the error -> exit_line's exit and line, and ending_of's code, detail and exit
ENDINGS = [
    ("a-coded-message", InputError("missing_file: g.yaml"), (66, "missing_file: g.yaml", "missing_file", "g.yaml", 66)),
    ("words-only", InputError("words only"), (1, "words only", None, "words only", 1)),
    ("an-own-code-apart-from-the-words", Carried("unknown_keys: x"), (66, "unknown_keys: x", "missing_file", "unknown_keys: x", 66)),
    ("a-failed-child", subprocess.CalledProcessError(2, ["python3", "analyze.py"]), (
        1, "subprocess_failed: python3 analyze.py exited 2", "subprocess_failed", "python3 analyze.py exited 2", 1)),
    ("a-failed-shell-command", subprocess.CalledProcessError(3, "make all"), (
        1, "subprocess_failed: m a k e   a l l exited 3", "subprocess_failed", "m a k e   a l l exited 3", 1)),
]


@pytest.mark.parametrize("error, value", [pytest.param(*row[1:], id=row[0]) for row in ENDINGS])
def test_the_line_and_the_ending(error, value, capsys):
    code = exit_line(error)
    ending = ending_of(error)
    assert (code, capsys.readouterr().err.removeprefix("error: ").rstrip("\n"), ending.code, ending.detail, ending.exit) == value
