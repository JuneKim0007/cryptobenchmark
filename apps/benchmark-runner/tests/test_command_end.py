"""How a command ends: pipeline.py and facade.py, run as a child or through pipeline.logged() in-process, each failure kind one coded line on
stderr and its exit; a refused flag combination the parser's exit 2 and exactly one line."""
import json
import os
import re
import signal
import subprocess
import sys
import urllib.error

import pytest

import failure
import pipeline
from cryptobench.shared import paths
from cryptobench.shared.device.adb import DeviceError
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.flags import LEVEL_ENV
from cryptobench.shared.paths import UNIT_CRYPTO_LOG, RunTree
from cryptobench.shared.results import layout
from cryptobench.shared.stop.interrupt import Interrupted
from testkit.capture import exit_of

ENTRIES = {"pipeline": pipeline.__file__, "facade": str(paths.code_root() / "apps/cli/facade.py")}
pytestmark = pytest.mark.isolated_logging(log_attach.LIBRARY_ROOT)

REFUSALS = [
    (["--probe", "--bench"], "--probe, --identify: no measuring, so neither goes with --bench, --harness or --interop"),
    (["--harness", "harness.yaml"], "--harness: scopes are checked only on a --device run"),
    (["--check", "--probe"], "--check: runs alone with --bench or --device, without --probe, --identify, --harness or --interop"),
    (["--session", "s.yaml", "--probe-store", "store"], "--session: discovery and probeStore are session.yaml keys, so it goes with no --discovery or --probe-store"),
    (["--device", "--discovery", "reuse"], "--discovery reuse: a device run probes the device it measures"),
    (["--device", "--discovery", "verify"], "--discovery verify: a --device run with --probe-store DIR checks the stored probe of this build"),
    (["--probe-store", "store"], "--probe-store: read only by --discovery verify"),
    (["--suppress-errors", "EMULATOR"], "--suppress-errors: only a --device run reaches androidx.benchmark"),
    (["--energy-accept-unresponsive"], "--energy-accept-unresponsive: only a --device run captures energy"),
    (["--reconnect-wait-minutes", "5"], "--reconnect-wait-minutes, --reconnect-poll-seconds: only a --device run waits for its device"),
    (["--device", "--reconnect-poll-seconds", "-1"], "--reconnect-wait-minutes, --reconnect-poll-seconds: negative"),
    (["--per-suite", "--identify"], "--per-suite: places a run's folder, so it goes with no --identify or --harness"),
    (["--devices", "--bench"], "--devices: lists the attached devices and runs alone"),
    (["--audit", "results", "--device"], "--audit: reads a campaign's results and runs alone"),
    (["--check-session", "s.yaml", "--device"], "--check-session: resolves a session and runs alone"),
    (["--session", "s.yaml", "--bench"], "--session: picks each worker's mode and config itself, so it goes with no mode, --config or --per-suite"),
]
# every refusal pipeline.py has is a row; the rows' order is not its precedence (refused-first-match is)
assert sorted(m for _f, m in REFUSALS) == sorted(m for _r, m in pipeline.REFUSED)
LOUD = {LEVEL_ENV: "loud"}
NEXT = codes()["interrupted"]["next"]
# how a row's expected text meets stderr's last line (the parser prints usage before it); "one": the only line starts with it
LAST = {"one": lambda last, text: last.startswith(text), "last": str.__eq__, "starts": str.startswith, "ends": str.endswith, "in": lambda last, text: text in last}
INVALID_LEVEL = ("ends", f"error: log_level_invalid: {LEVEL_ENV}: 'loud' is not one of debug, info, notice, warn, error")


def raising(error):
    def main():
        raise error
    return main


def failed_run_logged(folder):
    def main():
        process_log.coded("plan_not_pulled: adb lost")
        layout.announce(folder)
        raise CommandError("refused_plan: metrics [ALLOCATION]")
    return main


def run_files_kept(folder):
    lines = [line.split(" ", 1)[1] for line in (folder / UNIT_CRYPTO_LOG).read_text().splitlines()]
    events = [json.loads(line) for line in RunTree(folder).log.events.read_text().splitlines()]
    return re.fullmatch(r"\[info\] run \S+ started: .+", lines[0]) and lines[1:4] == [
        "[notice] plan_not_pulled: adb lost", f"[info] results:   {folder}", "[error] refused_plan: metrics [ALLOCATION]"] \
        and re.fullmatch(r"\[info\] run \S+ ended: failed in \d+\.\ds", lines[4]) and len(lines) == 5 \
        and [e["event"] for e in events] == ["run_start", "log", "log", "log", "run_end"] and events[-1]["outcome"] == "failed"


def unknown_key_settings(folder):
    (folder / "s.yaml").write_text("schemaVersion: 1\nruns: {}\n")
    return ["--settings", str(folder / "s.yaml"), "--check", "-q"]


ROWS = [
    *[pytest.param("pipeline", flags, {}, (2, "", f"error: usage: {message}\n"), id="refused " + " ".join(flags)) for flags, message in REFUSALS],
    pytest.param("pipeline", ["--bench"], {"CRYPTOBENCH_SUPPRESS_ERRORS": "EMULATOR"},
                 (2, "", "error: usage: --suppress-errors: only a --device run reaches androidx.benchmark\n"), id="refused-suppress-variable"),
    pytest.param("pipeline", ["--probe", "--bench", "--check", "--energy-accept-unresponsive"], {}, (2, "", f"error: usage: {REFUSALS[0][1]}\n"),
                 id="refused-first-match"),
    pytest.param("pipeline", ["--bench", "--device"], {},
                 (2, "", ("last", "pipeline.py: error: argument --device: not allowed with argument --bench")), id="argparse-bench-with-device"),
    pytest.param("pipeline", lambda folder: ["--config", str(folder / "absent.yaml"), "--bench", "--stacktrace"], {},
                 (66, "", "error: missing_file: {folder}/absent.yaml (--config)\n"), id="stacktrace-stop-is-one-line"),
    pytest.param("pipeline", lambda folder: ["--audit", str(folder)], {}, (0, "wrote:     {folder}/audit.yaml\n", "", lambda folder: [p.name for p in folder.iterdir()] == ["audit.yaml"]), id="audit-runs-alone"),
    pytest.param("pipeline", lambda folder: ["--check-session", str(folder / "absent.yaml")], LOUD, (2, None, INVALID_LEVEL),
                 id="pipeline-inherited-level-invalid"),
    pytest.param("pipeline", ["-q", "--log-level", "debug"], {}, (2, None, ("in", "not allowed with argument")), id="pipeline-quiet-with-level"),
    pytest.param("facade", lambda folder: ["--settings", str(folder / "absent.yaml"), "--check"], LOUD, (2, None, INVALID_LEVEL),
                 id="facade-inherited-level-invalid"),
    pytest.param("facade", lambda folder: ["--settings", str(folder / "absent.yaml"), "--check", "-q"], {}, (1, "", ("starts", "error: facade check: ")),
                 id="facade-quiet-keeps-a-failed-check"),
    pytest.param("facade", unknown_key_settings, {}, (1, "", ("starts", "error: facade check: unknown_key: ['runs'] in ")),
                 id="facade-quiet-unknown-key"),
    pytest.param(failed_run_logged, [], {}, (1, "notice: plan_not_pulled: adb lost\nresults:   {folder}\n",
                                             "error: refused_plan: metrics [ALLOCATION]\n", run_files_kept), id="logged-failed-run-keeps-its-files"),
    pytest.param(lambda _f: lambda: failure.fail("device_lost: gone"), [], {}, (69, "", "error: device_lost: gone\n"), id="logged-coded-fail-once"),
    pytest.param(lambda _f: lambda: failure.fail("some_code: detail"), [], {}, (1, "", "error: some_code: detail\n"),
                 id="logged-uncoded-fail-exits-1"),
    pytest.param(lambda _f: raising(SystemExit(2)), [], {}, (2, "", ""), id="logged-parser-exit-untouched"),
    pytest.param(lambda _f: raising(InputError("missing_file: g.yaml")), [], {}, (66, "", "error: missing_file: g.yaml\n"),
                 id="logged-raised-is-its-exit-line"),
    pytest.param(lambda _f: raising(DeviceError("no_device: x")), [], {}, (69, "", "error: no_device: x\n"), id="logged-device-class"),
    *[pytest.param(lambda _f, e=error: raising(e), [], {}, (exit, "", ("starts" if exit == 70 else "one", line)), id=f"logged-{name}") for error, exit, line, name in (
        (CommandError("nothing_measured: x"), 1, "error: nothing_measured: x", "class-failed"),
        (InputError("unreadable_yaml: g.yaml: bad"), 65, "error: unreadable_yaml: g.yaml: bad", "class-data"),
        (KeyError("files"), 70, "error: bug: KeyError: 'files'", "class-bug"),
        (CommandError("device_busy: x"), 75, "error: device_busy: x", "class-busy"),
        (InputError("unknown_keys: x"), 78, "error: unknown_keys: x", "class-config"),
        (subprocess.CalledProcessError(3, ["x"]), 1, "error: subprocess_failed: x exited 3", "child-subprocess-failed"),
        (urllib.error.HTTPError("http://x", 500, "down", None, None), 70, "error: bug: HTTPError: HTTP Error 500: down", "http-status-is-no-code"),
        (Interrupted(signal.SIGINT), 130, f"error: interrupted: stopped by SIGINT; next: {NEXT}", "signal-sigint"),
        (Interrupted(signal.SIGHUP), 129, f"error: interrupted: stopped by SIGHUP; next: {NEXT}", "signal-sighup"),
        (KeyboardInterrupt(), 130, f"error: interrupted: stopped by SIGINT; next: {NEXT}", "bare-keyboard-interrupt"))],
    pytest.param(lambda _f: raising(Interrupted(15)), [], {}, (143, "", f"error: interrupted: stopped by SIGTERM; next: {NEXT}\n"),
                 id="logged-signal-128-plus"),
]

# a row whose entry is a script runs it as a child
ROWS = [pytest.param(*row.values, marks=[*row.marks, *([pytest.mark.process] if isinstance(row.values[0], str) else [])], id=row.id) for row in ROWS]


@pytest.mark.parametrize("entry, argv, env, expected", ROWS)
def test_command_end(entry, argv, env, expected, tmp_path, monkeypatch, capsys):
    argv = argv(tmp_path) if callable(argv) else argv
    if isinstance(entry, str):
        clean = {k: v for k, v in os.environ.items() if k != "CRYPTOBENCH_SUPPRESS_ERRORS"}
        done = subprocess.run([sys.executable, ENTRIES[entry], *argv], env={**clean, **env}, capture_output=True, text=True, timeout=60)
        code, out, err = done.returncode, done.stdout, done.stderr
    else:
        monkeypatch.setattr(pipeline, "main", entry(tmp_path))
        monkeypatch.setattr(sys, "argv", ["pipeline.py"])
        code = exit_of(pipeline.logged)
        out, err = capsys.readouterr()
    exit, printed, line, check = (*expected, None)[:4]
    assert code == exit
    assert printed is None or out == printed.format(folder=tmp_path)
    if isinstance(line, tuple):
        assert LAST[line[0]](err.splitlines()[-1], line[1]) and (line[0] != "one" or len(err.splitlines()) == 1), err
    else:
        assert err == line.format(folder=tmp_path), err
    assert check is None or check(tmp_path)
