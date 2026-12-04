"""The two phases of a facade run, each a guide child with every path named: crypto stops after the device stage, guided
works on the folder it wrote. Each prints one coded line; a failed crypto phase stops the next, unless it ended in a bug after
its device stage was done."""
import json
import pathlib
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

from cryptobench.shared import paths
from cryptobench.shared.document.document import read_json
from cryptobench.shared.errors.glossary import INTERRUPTED, exit_of
from cryptobench.pipeline.took import elapsed
from cryptobench.shared.log.attach import bind
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.process.deadline import Deadline
from cryptobench.shared.process.env import child_env
from cryptobench.shared.process.stop import PIPELINE_GRACE_SECONDS
from cryptobench.shared.stop.exit_line import BUG_CODE
from cryptobench.shared.stop.interrupt import signal_of
from perfrepair.surface import RESUME

# a stopped guide first gives its own pipeline.py child that child's grace
GUIDE_GRACE_SECONDS = PIPELINE_GRACE_SECONDS + 30


@dataclass(frozen=True)
class Outcome:
    code: int
    device: str | None = None
    run: str | None = None
    stop: str | None = None
    device_done: bool = False


def phase_env(index, root):
    """Pins what a child's own lookups could find: an in-process step takes no --perfrepair-config, so the variable says it."""
    env = child_env(withheld=("CRYPTOBENCH_CONFIG",), PERFREPAIR_CONFIG=str(index.llm_config), **{paths.BENCHMARK_ROOT_ENV: str(root)})
    return paths.with_app_imports(env)


def common_flags(index, settings_file, outcome_file):
    harness = ("--harness-config", str(index.harness_config)) if index.harness_config else ()
    return ["--perfrepair-config", str(index.llm_config), "--config", str(index.crypto_config), *harness,
            "--run-settings", str(settings_file), "--outcome", str(outcome_file)]


def crypto_flags(index):
    run_id = ("--run-id", index.run_id) if index.run_id else ()
    return ["--results-root", str(index.results), "--stop-after-device", *run_id, "--on-existing", index.on_existing]


def guided_flags(crypto):
    # resume: the crypto phase applied onExisting; overwrite here would clear what it just wrote
    return ["--device-results", crypto.device, "--run-id", crypto.run, "--on-existing", RESUME]


def _guide(index, flags, settings_file, outcome_file, root):
    command = [sys.executable, "-m", "perfrepair", "guide", *common_flags(index, settings_file, outcome_file), *flags]
    with subprocess.Popen(command, cwd=paths.code_root(), env=phase_env(index, root), start_new_session=True) as process, \
            Deadline(process, None, GUIDE_GRACE_SECONDS):
        code = process.wait()
    # a child a signal killed has -n; the facade ends as that signal would end it
    signum = signal_of(code)
    code = exit_of(INTERRUPTED, signum) if signum else code
    done = read_json(outcome_file, missing=None)
    if done is None:
        return Outcome(code)
    return Outcome(code, done.get("device"), done.get("run"), done.get("code"), done.get("deviceDone", False))


def _phase(phase, index, flags, settings_file, outcome_file, root):
    said(phase, "phase_started", f"guide {' '.join(flags)}")
    started = time.monotonic()
    outcome = _guide(index, flags, settings_file, outcome_file, root)
    elapsed(f"facade {phase}", started)
    return outcome


def _why(outcome):
    return f"{outcome.stop or 'no_code'} exit={outcome.code}"


def _guided_runs(crypto):
    # exit 70 alone is no sign: a device-step bug exits 70 too, and leaves the stage failed
    return crypto.device and crypto.run and (crypto.code == 0 or (crypto.code == exit_of(BUG_CODE) and crypto.device_done))


def said(phase, code, detail, level=None):
    """A facade line, `facade <phase>: <code>: <detail>`, at its code's level unless a level is given."""
    process_log.derive(process=f"facade {phase}").crypto_log(level, code, detail)


def run_phases(index, tree_document, root=None):
    """The worst exit of the phases that ran: a crypto bug's 70 outranks the guided phase's, except a signal's."""
    root = paths.code_root() if root is None else root
    with tempfile.TemporaryDirectory(prefix="facade-") as folder:
        folder = pathlib.Path(folder)
        settings_file = folder / "settings.json"
        settings_file.write_text(json.dumps(tree_document))
        crypto = _phase("crypto", index, crypto_flags(index), settings_file, folder / "crypto.json", root)
        if not _guided_runs(crypto):
            said("crypto", "crypto_failed", _why(crypto))
            said("guided", "guided_not_run", "the crypto phase failed")
            return crypto.code or 1
        if crypto.code:
            said("crypto", "crypto_failed", f"{_why(crypto)}; the device stage is done, so guided runs")
        else:
            said("crypto", "crypto_ok", f"device {crypto.device}, run {crypto.run}")
        bind(pathlib.Path(crypto.device))
        guided = _phase("guided", index, guided_flags(crypto), settings_file, folder / "guided.json", root)
        if guided.code == 0:
            said("guided", "guided_ok", f"the guide's summary is in {crypto.device}")
        else:
            said("guided", "guided_stopped", _why(guided))
        return guided.code if signal_of(guided.code) or not crypto.code else crypto.code
