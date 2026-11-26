"""The coded stderr lines the host Kotlin mains print, against gradle_runner.PASSED_ON: today's split, the dropped ones named."""
import pathlib
import re

from cryptobench.shared.device import gradle_runner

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

EMITTED = {"error:", "usage:", "warning:", "skipped:", "reused:", "energy_not_joined:", "not_in_plan:", "no_metrics:", "not_converted:",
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


def test_current_behaviour_every_printed_code_is_passed_on_but_runtime_differs():
    # error: and usage: belong to a failure, never passed on; runtime_differs: (MergeRunsKt) is dropped from terminal and manifest (C14)
    assert set(gradle_runner.PASSED_ON) <= EMITTED
    assert EMITTED - set(gradle_runner.PASSED_ON) - {"error:", "usage:"} == {"runtime_differs:"}


def test_current_behaviour_a_runtime_mismatch_is_not_passed_on(capsys):
    gradle_runner.pass_on(["not_merged: a: process 2: x", "runtime_differs: model: process 1 m, process 2 n", "merged=1 processes=2"])
    assert capsys.readouterr().out == "notice: not_merged: a: process 2: x\n"


def test_each_passed_on_line_takes_its_level_and_a_word_outside_codes_yaml_stays_plain(capsys):
    gradle_runner.pass_on(["warning: bundled_android_only: P", "skipped: Cipher X: no_key", "reused: probe.yaml", "error: x"])
    assert capsys.readouterr().out == "warning: bundled_android_only: P\nskipped: Cipher X: no_key\nreused: probe.yaml\n"


def test_a_skip_and_the_progress_after_it_are_not_the_failure():
    output = ["prepared=1 skipped=1", "skipped: Cipher X: no_key", "  Cipher_AES: median 12 ns/op", "error: nothing_measured"]
    assert gradle_runner.failure_message(output) == "nothing_measured"


def test_a_warning_before_a_refused_plan_leaves_the_refusal_as_the_failure():
    output = ["warning: bundled_android_only: P is bundled on Android only", "refused_plan: config.yaml: not_supported: metrics [ALLOCATION], "
              "this harness measures [TIME]", "FAILURE: Build failed with an exception."]
    assert gradle_runner.failure_message(output) == ("refused_plan: config.yaml: not_supported: metrics [ALLOCATION], this harness measures [TIME]")
