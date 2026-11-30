"""No test and no child it starts can start Gradle, whatever the call or environment; another program naming gradle in its words runs;
a `gradle`-marked test is free. Every row runs against stub gradle and gradlew on PATH, which leave a marker if a regression starts them."""
import os
import subprocess
import sys

import pytest

from testkit.nogradle import testkit_nogradle as guard
from testkit.plugin import NOGRADLE

STUB = "#!/bin/sh\ntouch \"$(dirname \"$0\")/ran-$(basename \"$0\")\"\n"


@pytest.fixture
def stubs(tmp_path, monkeypatch):
    """bin/gradle and bin/gradlew stubs, PATH holding them and the system tools only; yields the gradlew path."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in guard.PROGRAMS:
        (folder / name).write_text(STUB)
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(folder), "/usr/bin", "/bin"]))
    yield folder / "gradlew"
    assert sorted(p.name for p in folder.glob("ran-*")) == [], "a stub Gradle ran: the guard let a start through"


def child(code, env=None):
    return subprocess.run([sys.executable, "-c", f"import os, subprocess\n{code}"], capture_output=True, text=True, env=env)


def refused_in_child(code, env=None):
    done = child(code, env)
    return done.returncode != 0 and "nogradle: a test started Gradle" in done.stderr


def refused(call):
    try:
        call()
    except RuntimeError as error:
        return str(error).startswith("nogradle: a test started Gradle")
    return False


# row -> (call(gradlew stub, monkeypatch) -> refused?, expected)
ROWS = {
    "popen-argv": (lambda w, mp: refused(lambda: subprocess.Popen([str(w), "tasks"])), True),
    "popen-bare-gradle": (lambda w, mp: refused(lambda: subprocess.run(["gradle", "build"])), True),
    "shell-string": (lambda w, mp: refused(lambda: subprocess.run(f"cd /tmp && FOO=1 {w} build", shell=True)), True),
    "sh-c-in-argv": (lambda w, mp: refused(lambda: subprocess.run(["/bin/sh", "-c", f"{w} build"])), True),
    "bash-lc-in-argv": (lambda w, mp: refused(lambda: subprocess.run(["bash", "-lc", f"cd /tmp && {w} run"])), True),
    "env-prefix": (lambda w, mp: refused(lambda: subprocess.run(["/usr/bin/env", "gradle", "build"])), True),
    "executable": (lambda w, mp: refused(lambda: subprocess.run(["build"], executable=str(w))), True),
    "os-system": (lambda w, mp: refused(lambda: os.system(f"{w} build")), True),
    "os-exec": (lambda w, mp: refused(lambda: os.execv(str(w), [str(w)])), True),
    "posix-spawn": (lambda w, mp: refused(lambda: os.posix_spawn(str(w.with_name("gradle")), ["gradle"], {})), True),
    "git-log-naming-gradle": (lambda w, mp: refused(lambda: subprocess.run(["git", "log", "-1", "--", "apps/benchmark/gradle"], capture_output=True)), False),
    "grep-gradle": (lambda w, mp: refused(lambda: subprocess.run(["grep", "-c", "gradle", __file__], capture_output=True)), False),
    "echo-gradle-in-sh-c": (lambda w, mp: refused(lambda: subprocess.run(["sh", "-c", "echo 'gradle'"], capture_output=True)), False),
    "child-argv": (lambda w, mp: refused_in_child(f"subprocess.Popen([{str(w)!r}, 'tasks'])"), True),
    "child-gradle-on-path": (lambda w, mp: refused_in_child("subprocess.run(['gradle', 'build'])"), True),
    "child-shell-string": (lambda w, mp: refused_in_child(f"subprocess.run('{w} build', shell=True)"), True),
    "child-sh-c-in-argv": (lambda w, mp: refused_in_child(f"subprocess.run(['sh', '-c', '{w} build'])"), True),
    "child-os-system": (lambda w, mp: refused_in_child(f"os.system('{w} build')"), True),
    "child-exec": (lambda w, mp: refused_in_child(f"os.execv({str(w)!r}, [{str(w)!r}])"), True),
    "child-env-replaced": (lambda w, mp: refused_in_child(f"subprocess.Popen([{str(w)!r}])",
                                                          env={"PATH": os.environ["PATH"], "PYTHONPATH": "/elsewhere"}), True),
    "child-pythonpath-set-by-test": (lambda w, mp: (mp.setenv("PYTHONPATH", "/elsewhere"), refused_in_child(f"subprocess.Popen([{str(w)!r}])"))[1], True),
    "child-after-monkeypatch-undo": (lambda w, mp: (mp.undo(), refused_in_child(f"subprocess.Popen([{str(w)!r}])"))[1], True),
}


@pytest.mark.process
@pytest.mark.parametrize("row", ROWS, ids=list(ROWS))
def test_a_gradle_start_is_refused_and_another_program_runs(row, stubs, monkeypatch):
    call, expected = ROWS[row]
    assert call(stubs, monkeypatch) is expected


@pytest.mark.process
def test_a_positional_env_reaches_the_child_with_the_guard_first():
    process = subprocess.Popen([sys.executable, "-c", "import os; print(os.environ['PYTHONPATH'])"], -1, None, None, subprocess.PIPE,
                               None, None, True, False, None, {"PATH": os.environ["PATH"], "PYTHONPATH": "/elsewhere"}, text=True)
    out, _ = process.communicate()
    assert out.strip().split(os.pathsep) == [str(NOGRADLE), "/elsewhere"]


@pytest.mark.gradle
def test_a_gradle_marked_test_and_its_children_are_unguarded():
    assert not guard.active and str(NOGRADLE) not in os.environ.get("PYTHONPATH", "").split(os.pathsep)
