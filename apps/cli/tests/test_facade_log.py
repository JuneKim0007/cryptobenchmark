"""The facade takes the shared log flags: an invalid inherited level is refused before any check, and its children inherit the level it set."""
import os
import subprocess
import sys

from cryptobench.shared import paths
from cryptobench.shared.log.flags import LEVEL_ENV

FACADE = paths.code_root() / "apps/cli/facade.py"


def facade(*flags, env=None):
    return subprocess.run([sys.executable, str(FACADE), *flags], capture_output=True, text=True, env={**os.environ, **(env or {})}, timeout=60)


def test_an_invalid_inherited_level_is_refused(tmp_path):
    done = facade("--settings", str(tmp_path / "absent.yaml"), "--check", env={LEVEL_ENV: "loud"})
    assert done.returncode == 2 and done.stderr.splitlines()[-1].endswith(f"error: log_level_invalid: {LEVEL_ENV}: 'loud' is not one of debug, info, "
                                                                          "notice, warn, error")


def test_quiet_keeps_a_failed_check_s_outcome_on_stderr(tmp_path):
    done = facade("--settings", str(tmp_path / "absent.yaml"), "--check", "-q")
    assert done.returncode == 1 and done.stdout == "" and done.stderr.splitlines()[-1].startswith("error: facade check: ")


def test_a_failed_check_with_an_unknown_key_is_an_error_line_under_quiet(tmp_path):
    (tmp_path / "s.yaml").write_text("schemaVersion: 1\nruns: {}\n")
    done = facade("--settings", str(tmp_path / "s.yaml"), "--check", "-q")
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.splitlines()[-1].startswith("error: facade check: unknown_key: ['runs'] in ")
