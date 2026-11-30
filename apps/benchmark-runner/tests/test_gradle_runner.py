import re
import sys
import types
import unittest

import pytest

from cryptobench.shared.device import gradle_runner  # noqa: E402


class FailureMessage(unittest.TestCase):

    def test_the_tools_own_error_lines_and_their_indented_detail_are_kept(self):
        output = ["> Task :run", "error: missing_file: x.yaml", "  at global.yaml", "unrelated", "FAILURE: Build failed", "BUILD FAILED in 2s"]
        self.assertEqual("missing_file: x.yaml\n  at global.yaml", gradle_runner.failure_message(output))

    def test_without_one_the_last_lines_that_are_not_gradle_boilerplate_are_shown(self):
        output = ["a", "b", "FAILURE: Build failed", "* What went wrong", "boom", "* Try:", "BUILD FAILED"]
        self.assertEqual("a\nb\nboom", gradle_runner.failure_message(output))


if __name__ == "__main__":
    unittest.main()


def test_the_wrappers_first_run_lines_are_not_the_tools_output():
    first_run = ("Downloading https://services.gradle.org/distributions/gradle-9.5.1-bin.zip\n"
                 "............10%.............20%\n"
                 "Unzipping /home/u/.gradle/wrapper/dists/gradle-9.5.1-bin.zip to /home/u/.gradle/wrapper/dists\n"
                 "Set executable permissions for: /home/u/.gradle/wrapper/dists/gradle-9.5.1/bin/gradle\n"
                 "model: jvm\nsdkInt: 0\n")
    assert gradle_runner.tool_lines(first_run) == ["model: jvm", "sdkInt: 0"]


@pytest.mark.parametrize("printed, refused", [
    ("Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]\n", "install_failed: INSTALL_FAILED_INSUFFICIENT_STORAGE; "),
    ("> Task :android:installRelease\n* What went wrong:\nno device\n", "install_failed: no device; "),
], ids=["install-token", "gradle-reason"])
def test_a_failed_install_is_worded_by_the_one_failure_text(tmp_path, monkeypatch, printed, refused):
    from cryptobench.shared.device.adb import Device, DeviceError
    from cryptobench.shared.device import gradle_runner as runner
    monkeypatch.setattr(runner, "build", lambda *_a, **_k: types.SimpleNamespace(returncode=1, stdout=printed, stderr=""))
    with pytest.raises(DeviceError, match=f"^{re.escape(refused)}"):
        Device(tmp_path, False, False).install()
