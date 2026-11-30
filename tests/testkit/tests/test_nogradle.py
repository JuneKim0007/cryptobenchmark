"""A child a test starts cannot start Gradle: the plugin puts the guard first on its PYTHONPATH."""
import os
import subprocess
import sys

import pytest

from testkit.plugin import NOGRADLE


@pytest.mark.process
@pytest.mark.parametrize("argv", [["/repo/apps/benchmark/gradlew", "tasks"], ["/usr/local/bin/gradle", "build"]], ids=["wrapper", "gradle"])
def test_a_child_that_starts_gradle_is_refused(argv):
    child = subprocess.run([sys.executable, "-c", f"import subprocess; subprocess.Popen({argv!r})"], capture_output=True, text=True)
    assert child.returncode != 0 and "nogradle: a test child started Gradle" in child.stderr


def test_every_child_inherits_the_guard():
    assert os.environ["PYTHONPATH"].split(os.pathsep)[0] == str(NOGRADLE)
