"""What gradle_runner keeps of a host tool's output: each coded line a Kotlin main prints is logged at its kind, capped at warn, its error and
usage lines left to the failure; the failure line is the tool's own error lines, else the last lines that are not Gradle's."""
import pathlib
import re

import pytest

from cryptobench.shared.device import gradle_runner
from cryptobench.shared.log.levels import going_on, level_of
from cryptobench.shared.log.stdout import LEVEL_LABELS

ROOT = pathlib.Path(__file__).resolve().parents[3]
REPORT = ROOT / "apps/benchmark/modules/benchmark/src/main/kotlin"
# every main, plus the module files whose lines a main prints: Convert and the merges print dropped and notApplied; BenchKt's plan logs skips
PRINTED = sorted((ROOT / "apps/benchmark/cli/src/main/kotlin").glob("*.kt")) + [
    REPORT / "report/jetpack/JetpackResults.kt", REPORT / "report/jetpack/RunCountAudit.kt", REPORT / "report/Merge.kt",
    REPORT / "report/PassMerge.kt", REPORT / "check/RunnablePlan.kt"]
CODED = re.compile(r'(?:System\.err\.println\(\s*|dropped\s*\+=\s*|findings\s*\+=\s*)"([a-z_]+):')
# the label words a main prints before a line; skipped: is RunnablePlan's echo of a skip skipped.yaml holds
LABELS = {"error", "usage", "warning", "notice", "skipped"}


def printed_codes():
    """Each code a Kotlin main prints as its own stderr line, from the sources; not_merged (Merge.kt) is the scan's floor."""
    found = sorted({code for path in PRINTED for code in CODED.findall(path.read_text())} - LABELS)
    assert "not_merged" in found, found
    return found


@pytest.mark.parametrize("lines, out", [
    *[pytest.param([f"{code}: x: y"], f"{LEVEL_LABELS.get(going_on(level_of(code)), '')}{code}: x: y\n", id=f"printed-{code}")
      for code in printed_codes()],
    pytest.param(["not_merged: a: process 2: x", "runtime_differs: model: process 1 m, process 2 n", "merged=1 processes=2"],
                 "notice: not_merged: a: process 2: x\nnotice: runtime_differs: model: process 1 m, process 2 n\n", id="runtime-mismatch-progress-dropped"),
    pytest.param(["warning: not_supported: Cipher X on AndroidKeyStore", "warning: duplicate_name: p"],
                 "warning: not_supported: Cipher X on AndroidKeyStore\nwarning: duplicate_name: p\n", id="labelled-warning-of-an-error-kind-stays"),
    pytest.param(["notice: bundled_android_only: P", "notice: probe_reused: probe.yaml"],
                 "notice: bundled_android_only: P\nnotice: probe_reused: probe.yaml\n", id="labelled-notices-at-their-level"),
    pytest.param(["skipped: Cipher X: no_key", "error: x", "usage: Bench a b", "error: nothing_measured"], "", id="skip-error-usage-not-logged"),
])
def test_child_output(lines, out, capsys):
    gradle_runner.pass_on(lines)
    assert capsys.readouterr() == (out, "")


@pytest.mark.parametrize("output, failure", [
    (["> Task :run", "error: missing_file: x.yaml", "  at global.yaml", "unrelated", "FAILURE: Build failed", "BUILD FAILED in 2s"],
     "missing_file: x.yaml\n  at global.yaml"),
    (["a", "b", "FAILURE: Build failed", "* What went wrong", "boom", "* Try:", "BUILD FAILED"], "a\nb\nboom"),
    (["prepared=1 skipped=1", "skipped: Cipher X: no_key", "  Cipher_AES: median 12 ns/op", "error: nothing_measured"], "nothing_measured"),
    (["notice: bundled_android_only: P is bundled on Android only", "refused_plan: config.yaml: not_supported: metrics [ALLOCATION], "
      "this harness measures [TIME]", "FAILURE: Build failed with an exception."],
     "refused_plan: config.yaml: not_supported: metrics [ALLOCATION], this harness measures [TIME]"),
], ids=["own-error-lines-and-their-detail", "else-the-last-lines-not-gradle-s", "skip-and-progress-not-the-failure", "warning-before-a-refused-plan"])
def test_failure_message(output, failure):
    assert gradle_runner.failure_message(output) == failure


def test_tool_lines_drop_the_wrapper_s_first_run():
    first_run = ("Downloading https://services.gradle.org/distributions/gradle-9.5.1-bin.zip\n"
                 "............10%.............20%\n"
                 "Unzipping /home/u/.gradle/wrapper/dists/gradle-9.5.1-bin.zip to /home/u/.gradle/wrapper/dists\n"
                 "Set executable permissions for: /home/u/.gradle/wrapper/dists/gradle-9.5.1/bin/gradle\n"
                 "model: jvm\nsdkInt: 0\n")
    assert gradle_runner.tool_lines(first_run) == ["model: jvm", "sdkInt: 0"]
