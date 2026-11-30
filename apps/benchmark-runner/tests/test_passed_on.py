"""The coded stderr lines the host Kotlin mains print and what gradle_runner logs of them: each coded line at its kind, capped at warn, error lines
left to the failure; a streamed run logs the same records once its tool has exited."""
import logging
import pathlib
import re
import sys

import pytest

from cryptobench.shared.device import gradle_runner
from cryptobench.shared.log import stdout
from cryptobench.shared.log.emit import EVENT_ATTR, LOGGER

ROOT = pathlib.Path(__file__).resolve().parents[3]
CLI = ROOT / "apps/benchmark/cli/src/main/kotlin"
REPORT = ROOT / "apps/benchmark/modules/benchmark/src/main/kotlin"
# every main, plus the module files whose lines a main prints: Convert and the merges print dropped and notApplied; BenchKt's plan logs skips
PRINTED = sorted(CLI.glob("*.kt")) + [
    REPORT / "report/jetpack/JetpackResults.kt", REPORT / "report/jetpack/RunCountAudit.kt", REPORT / "report/Merge.kt",
    REPORT / "report/PassMerge.kt", REPORT / "check/RunnablePlan.kt"]
CODED = re.compile(r'(?:System\.err\.println\(\s*|dropped\s*\+=\s*|findings\s*\+=\s*)"([a-z_]+:)')
# any string literal opening with a code, however it reaches stderr
LITERAL = re.compile(r'"([a-z_]+:)[ "$]')

# skipped: is RunnablePlan's echo of a skip skipped.yaml holds; the runner no longer logs it
EMITTED = {"error:", "usage:", "warning:", "notice:", "skipped:", "energy_not_joined:", "not_in_plan:", "no_metrics:", "not_converted:",
           "allocation_runs_changed:", "not_merged:", "runtime_differs:"}
# codes of exception messages: a main prints them after error:, never as their own line
RAISED = {"missing_field:", "missing_file:", "nothing_converted:", "nothing_measured:", "nothing_merged:", "nothing_prepared:", "unequal_samples:"}
# codes of notes a main prints after warning: and writes into report.yaml
NOTED = {"bundled_android_only:"}


def emitted():
    return {code for path in PRINTED for code in CODED.findall(path.read_text())}


def test_the_coded_lines_the_mains_print_are_today_s_set():
    assert emitted() == EMITTED


def test_every_coded_literal_is_a_printed_or_raised_code():
    literals = {code for path in PRINTED for code in LITERAL.findall(path.read_text())}
    assert literals == EMITTED | RAISED | NOTED


def test_every_printed_code_but_the_failure_s_is_logged_at_its_kind(capsys):
    printed = sorted(EMITTED - {"error:", "usage:", "warning:", "notice:", "skipped:"})
    gradle_runner.pass_on([f"{code} x: y" for code in printed] + ["usage: Bench a b", "error: nothing_measured"])
    out = capsys.readouterr().out.splitlines()
    assert [line.split(": ")[-3 if line.startswith("notice: ") else 0] + ":" for line in out] == printed


def test_a_runtime_mismatch_reaches_the_log(capsys):
    gradle_runner.pass_on(["not_merged: a: process 2: x", "runtime_differs: model: process 1 m, process 2 n", "merged=1 processes=2"])
    assert capsys.readouterr().out == "notice: not_merged: a: process 2: x\nnotice: runtime_differs: model: process 1 m, process 2 n\n"


def test_a_dynamic_warning_with_an_error_kind_code_stays_a_warning(capsys):
    gradle_runner.pass_on(["warning: not_supported: Cipher X on AndroidKeyStore", "warning: duplicate_name: p"])
    assert capsys.readouterr() == ("warning: not_supported: Cipher X on AndroidKeyStore\nwarning: duplicate_name: p\n", "")


def test_the_kotlin_labels_are_the_tty_s():
    labels = {label for path in PRINTED for label in re.findall(r'"(warning|error): ', path.read_text())}
    assert {f"{label}: " for label in labels} == {stdout.WARNING, stdout.ERROR}


TOOL = ("import sys, time\nprint('probe.yaml')\nprint('warning: reuse_refused: key differs', file=sys.stderr, flush=True)\n"
        "print('not_converted: a: no row', file=sys.stderr, flush=True)\nsys.stdout.write('x' * 1048576 + '\\n')\n"
        "time.sleep(0.3)\nopen(sys.argv[1], 'w').close()\n")


def records(caplog):
    return [(r.levelname, getattr(r, EVENT_ATTR)["data"]["code"], getattr(r, EVENT_ATTR)["detail"]) for r in caplog.records
            if hasattr(r, EVENT_ATTR)]


@pytest.fixture
def tool(tmp_path, monkeypatch):
    ended = tmp_path / "ended"
    monkeypatch.setattr(gradle_runner, "WRAPPER", pathlib.Path(sys.executable))
    monkeypatch.setattr(gradle_runner, "_command", lambda *_a, **_k: [sys.executable, "-c", TOOL, str(ended)])
    return ended


@pytest.mark.parametrize("stream", [False, True])
def test_a_streamed_and_a_captured_run_log_the_same_records(tool, caplog, stream):
    with caplog.at_level(logging.DEBUG, logger=LOGGER.name):
        lines = gradle_runner.run("", False, stream, main_class="ProbeKt")
    assert lines[0] == "probe.yaml" and len(lines[1]) == 1048576
    assert records(caplog) == [("NOTICE", "reuse_refused", "key differs"), ("NOTICE", "not_converted", "a: no row")]


def test_a_streamed_tool_writes_no_record_while_it_runs(tool, monkeypatch):
    written, relayed = [], []
    monkeypatch.setattr(gradle_runner.process_log, "adopt", lambda output: written.append((tool.exists(), output)))
    monkeypatch.setattr(gradle_runner, "relay", lambda line: relayed.append((tool.exists(), line)))
    gradle_runner.run("", False, True, main_class="BenchKt")
    assert relayed == [(False, "warning: reuse_refused: key differs"), (False, "not_converted: a: no row")]
    assert written == [(True, "warning: reuse_refused: key differs\nnot_converted: a: no row")]


def test_each_logged_line_takes_its_level_and_a_line_with_neither_label_nor_code_is_not_logged(capsys):
    gradle_runner.pass_on(["notice: bundled_android_only: P", "notice: probe_reused: probe.yaml", "skipped: Cipher X: no_key", "error: x"])
    assert capsys.readouterr().out == "notice: bundled_android_only: P\nnotice: probe_reused: probe.yaml\n"


def test_a_skip_and_the_progress_after_it_are_not_the_failure():
    output = ["prepared=1 skipped=1", "skipped: Cipher X: no_key", "  Cipher_AES: median 12 ns/op", "error: nothing_measured"]
    assert gradle_runner.failure_message(output) == "nothing_measured"


def test_a_warning_before_a_refused_plan_leaves_the_refusal_as_the_failure():
    output = ["notice: bundled_android_only: P is bundled on Android only", "refused_plan: config.yaml: not_supported: metrics [ALLOCATION], "
              "this harness measures [TIME]", "FAILURE: Build failed with an exception."]
    assert gradle_runner.failure_message(output) == ("refused_plan: config.yaml: not_supported: metrics [ALLOCATION], this harness measures [TIME]")
