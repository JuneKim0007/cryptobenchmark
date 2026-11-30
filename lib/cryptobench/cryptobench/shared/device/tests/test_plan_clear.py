"""The plan's output clear: stale captures stopped before any file goes, exact paths in the perfetto folder, a file the shell keeps a warning
once; the plan push clears before the device state is read."""
import pytest

from cryptobench.shared.device.plan import clear_outputs, outputs, push
from cryptobench.shared.log.problems import kept_in
from testkit.fakes.device import ScriptedShell

KEPT = "rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied\n"
WARNED = ["output_kept: rm: /data/misc/perfetto-traces/trace_output.pb: Permission denied"]


def cleared(times):
    def clear(device, problems):
        for n in range(times):
            clear_outputs(device, ("prepared.yaml",) if n else (), problems)
    return clear


def pushed(device, _problems):
    push(device, [], cleared=lambda: device.calls.append("state"))


@pytest.mark.parametrize("answers, act, commands, warned", [
    ({"pidof": "77\n"}, cleared(1), ["pidof", "kill", "[", "rm"], []),
    ({"rm -f": KEPT}, cleared(1), None, WARNED),
    ({"rm -f": KEPT}, cleared(2), None, WARNED),
    ({"cmd": "Success"}, pushed, ["pidof", "rm", "state"], []),
], ids=["stale-captures-stopped-first", "kept-file-one-warning", "kept-again-not-warned-twice", "push-clears-before-the-state-read"])
def test_clear_outputs(answers, act, commands, warned, capsys):
    device, problems = ScriptedShell(answers, sdk=36), []
    device.push_files = lambda *_files: device.calls.append("push")
    with kept_in(problems):
        act(device, problems)
    called = [c.split()[0] for c in device.calls]
    assert commands is None or [c for c in called if c in commands] == commands
    assert problems == warned and capsys.readouterr().out.count("output_kept") == len(warned)


@pytest.mark.parametrize("sdk, path", [(36, "/data/misc/perfetto-traces/trace_output.pb"), (28, "/data/local/tmp/trace_output.pb")],
                         ids=["api36-exact-perfetto-path", "api28-scratch-folder"])
def test_outputs(sdk, path):
    found = outputs(ScriptedShell(sdk=sdk))
    assert path in found and [p for p in found if p.startswith("/data/misc/perfetto-traces/")] == ([path] if sdk >= 29 else [])
