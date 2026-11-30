"""Compiles the android test sources with Gradle; returns the compiler's error lines, empty when it passed."""
import re

from cryptobench.shared.device import gradle_runner
from cryptobench.shared import paths

TASK = ":android:compileReleaseAndroidTestJavaWithJavac"
ERROR = re.compile(r"^(e: |.*\.java:\d+: error: )")


def errors(output, root):
    lines = [line.strip().replace(f"file://{root}/", "").replace(f"{root}/", "") for line in output.splitlines() if ERROR.match(line.strip())]
    return list(dict.fromkeys(lines))[:8]


def gradle(root):
    result = gradle_runner.build(root, [TASK, "-q"], "compile", paths.android_env())
    if result.returncode == 0:
        return []
    output = result.stdout + result.stderr
    return errors(output, root) or gradle_runner.failure_message(output.splitlines()).splitlines()
