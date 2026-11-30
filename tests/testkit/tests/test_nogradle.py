"""No test and no child it starts can start Gradle, whatever the call or environment; a `gradle`-marked test is free."""
import os
import subprocess
import sys

import pytest

from testkit.nogradle import testkit_nogradle as guard
from testkit.plugin import NOGRADLE

WRAPPER = "/repo/apps/benchmark/gradlew"


def child(code, **options):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, **options)


def in_child(start, env=None):
    done = child(f"import os, subprocess\n{start}", env=env)
    return done.returncode != 0 and "nogradle: a test started Gradle" in done.stderr


def refused(call, *arguments, **options):
    with pytest.raises(RuntimeError, match="^nogradle: a test started Gradle"):
        call(*arguments, **options)
    return True


ROWS = {
    "in-process-popen": lambda mp: refused(subprocess.Popen, [WRAPPER, "tasks"]),
    "in-process-shell-string": lambda mp: refused(subprocess.run, f"cd /x && {WRAPPER} build", shell=True),
    "in-process-exec": lambda mp: refused(os.execv, WRAPPER, [WRAPPER]),
    "in-process-spawn": lambda mp: refused(os.posix_spawn, "/usr/bin/gradle", ["gradle"], {}),
    "child-argv": lambda mp: in_child(f"subprocess.Popen([{WRAPPER!r}, 'tasks'])"),
    "child-gradle-on-path": lambda mp: in_child("subprocess.run(['gradle', 'build'])"),
    "child-shell-string": lambda mp: in_child(f"subprocess.run('{WRAPPER} build', shell=True)"),
    "child-exec": lambda mp: in_child(f"os.execv({WRAPPER!r}, [{WRAPPER!r}])"),
    "child-env-replaced": lambda mp: in_child(f"subprocess.Popen([{WRAPPER!r}])", env={"PATH": os.environ["PATH"], "PYTHONPATH": "/elsewhere"}),
    "child-pythonpath-set-by-test": lambda mp: (mp.setenv("PYTHONPATH", "/elsewhere"), in_child(f"subprocess.Popen([{WRAPPER!r}])"))[1],
    "after-monkeypatch-undo": lambda mp: (mp.undo(), in_child(f"subprocess.Popen([{WRAPPER!r}])"))[1],
}


@pytest.mark.process
@pytest.mark.parametrize("row", ROWS, ids=list(ROWS))
def test_gradle_is_refused(row, monkeypatch):
    assert ROWS[row](monkeypatch)


def test_a_child_and_the_test_may_start_other_programs():
    assert child("import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-c', 'print(1)']).returncode)").returncode == 0
    assert not guard.starts_gradle(["python", "-c", f"open({WRAPPER!r})"]) and not guard.starts_gradle("echo gradle-free")


@pytest.mark.gradle
def test_a_gradle_marked_test_and_its_children_are_unguarded():
    assert not guard.active and str(NOGRADLE) not in os.environ.get("PYTHONPATH", "").split(os.pathsep)
