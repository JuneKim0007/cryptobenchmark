"""The manafa source on the host: its process (manafa_session.py), started around the measured window."""
import json, pathlib, subprocess

from cryptobench.shared import paths
from cryptobench.shared.errors.failures import EnergyError
from .runner import TOOLS, case_arguments
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.tty import dump

SESSION = TOOLS / "manafa_session.py"
LOG = "manafa.log"
CANNOT_START = "manafa_cannot_start"


def _last_line(text):
    lines = text.strip().splitlines()
    return lines[-1] if lines else ""


class ManafaSource:
    MODULE = "manafa"
    # before each measured case and each timed process the runner stops every perfetto but the rails session, manafa's too, so only dry is covered
    CAPTURES = ("dry",)
    REQUIREMENTS = ("requirements.txt", "requirements-manafa.txt")

    def __init__(self, host, idle_seconds):
        self.host, self.idle_seconds = host, idle_seconds
        self.process = None

    def python(self):
        # the process runs in its own folder; a venv's python is a symlink that must not be resolved
        return str(pathlib.Path(self.host.python).absolute()) if "/" in self.host.python else self.host.python

    def preflight(self, _session, discovery, _accept_unresponsive, _held):
        """A capability check, not an idle baseline: manafa subtracts no idle, so the reading is not held."""
        folder = paths.Discovery(discovery).energy_preflight
        folder.mkdir(exist_ok=True)
        capability = paths.Discovery(discovery).energy.resolve()
        try:
            result = subprocess.run([self.python(), str(SESSION), "--check", str(self.idle_seconds), "--capability", str(capability)],
                                    capture_output=True, text=True, cwd=folder, env=self.host.adb_environment(), timeout=self.host.timeout)
        except subprocess.TimeoutExpired:
            raise self.host.expired("manafa pre-flight") from None
        if result.returncode != 0:
            if self.host.stacktrace:
                dump(result.stderr)
            raise EnergyError(_last_line(result.stdout) or f"{CANNOT_START}: {_last_line(result.stderr)}")
        process_log.adopt(result.stdout)
        return paths.Discovery(discovery).energy

    def idle_end(self, _session, _discovery, _held):
        """manafa subtracts no idle: there is nothing to bracket."""
        return False

    def window(self, _session, folder, _captures):
        return ManafaWindow(self, paths.Measurement(pathlib.Path(folder).resolve()).manafa)

    def joules(self, *case_paths):
        if self.process is None:
            raise EnergyError("manafa_not_started: joules without a window around the run")
        process, self.process = self.process, None
        request = [str(a.resolve()) if isinstance(a, pathlib.Path) else str(a) for a in case_arguments(*case_paths)]
        try:
            output, _ = process.communicate(json.dumps(request) + "\n", timeout=self.host.timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            raise self.host.expired("manafa joules") from None
        if process.returncode != 0:
            raise EnergyError(_last_line(output) or f"manafa_failed: exit {process.returncode}")
        process_log.adopt(output)


class ManafaWindow:

    def __init__(self, source, folder):
        self.source, self.folder = source, folder

    def __enter__(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.folder / LOG, "w") as log:
            process = subprocess.Popen([self.source.python(), str(SESSION)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=log, text=True, cwd=self.folder, env=self.source.host.adb_environment())
        answer = process.stdout.readline().strip()
        if answer != "started":
            process.wait()
            raise EnergyError(answer or f"{CANNOT_START}: {_last_line((self.folder / LOG).read_text())}")
        self.source.process = process
        return self

    def __exit__(self, failure, _value, _traceback):
        process = self.source.process
        if failure is not None:
            # end of input stops the session and writes nothing
            self.source.process = None
            process.communicate()
            return False
        process.stdin.write("stop\n")
        process.stdin.flush()
        if process.stdout.readline().strip() != "stopped":
            raise EnergyError(f"manafa_failed: no answer to stop, see {self.folder / LOG}")
        return False
