"""pipeline.py's refused flag combinations as the command reports them: the parser's exit 2 and exactly one error line on stderr."""
import os, pathlib, subprocess, sys

import pytest

import pipeline

PIPELINE = pathlib.Path(__file__).resolve().parents[1] / "pipeline.py"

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


def command(*flags, **env):
    clean = {k: v for k, v in os.environ.items() if k != "CRYPTOBENCH_SUPPRESS_ERRORS"}
    return subprocess.run([sys.executable, str(PIPELINE), *flags], env={**clean, **env}, capture_output=True, text=True, timeout=60)


def test_the_refusal_table_has_its_rows_in_this_order():
    assert [message for _refused, message in pipeline.REFUSED] == [message for _flags, message in REFUSALS]


@pytest.mark.parametrize("flags, message", REFUSALS, ids=[" ".join(f) for f, _m in REFUSALS])
def test_a_refused_combination_exits_2_with_its_one_line(flags, message):
    done = command(*flags)
    assert (done.returncode, done.stdout, done.stderr) == (2, "", f"error: usage: {message}\n")


def test_the_first_refusal_that_matches_is_the_one_reported():
    done = command("--probe", "--bench", "--check", "--energy-accept-unresponsive")
    assert done.stderr == f"error: usage: {REFUSALS[0][1]}\n"


def test_bench_with_device_is_refused_by_argparse_with_exit_2():
    done = command("--bench", "--device")
    assert done.returncode == 2 and done.stdout == ""
    assert done.stderr.splitlines()[-1] == "pipeline.py: error: argument --device: not allowed with argument --bench"


def test_a_stop_under_stacktrace_is_one_error_line_without_a_traceback(tmp_path):
    missing = tmp_path / "absent.yaml"
    done = command("--config", str(missing), "--bench", "--stacktrace")
    assert (done.returncode, done.stderr) == (66, f"error: missing_file: {missing} (--config)\n")


def test_audit_runs_alone_before_any_config_and_writes_only_audit_yaml(tmp_path):
    done = command("--audit", str(tmp_path))
    assert (done.returncode, done.stdout, done.stderr) == (0, f"wrote:     {tmp_path.resolve() / 'audit.yaml'}\n", "")
    assert [p.name for p in tmp_path.iterdir()] == ["audit.yaml"]
