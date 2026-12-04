"""The two phases of a facade run, each a guide child with every path named: crypto stops after the device stage, guided
works on the folder it wrote. Each prints one coded line; the guided phase runs when the crypto phase's device stage is done and no
signal ended it."""
import json
import pathlib
import subprocess
import sys
import tempfile
import time

from cryptobench.shared import paths
from cryptobench.shared.errors.glossary import INTERRUPTED, exit_of
from cryptobench.pipeline.took import elapsed
from cryptobench.shared.log.attach import bind
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.process.deadline import Deadline
from cryptobench.shared.process.env import child_env
from cryptobench.shared.process.stop import PIPELINE_GRACE_SECONDS
from cryptobench.shared.stop import outcome_file
from cryptobench.shared.stop.ending import FAILED, Ending, ending_of, precedence
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.stop.interrupt import signal_of
from perfrepair.surface import RESUME

# a stopped guide first gives its own pipeline.py child that child's grace
GUIDE_GRACE_SECONDS = PIPELINE_GRACE_SECONDS + 30
# the guided phase skipped: it ends as its crypto phase's failure would, 1 at least
NOT_RUN = Ending(FAILED, "guided_not_run", exit=1, logged=True)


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


def guided_flags(fields):
    # resume: the crypto phase applied onExisting; overwrite here would clear what it just wrote
    return ["--device-results", fields["device"], "--run-id", fields["run"], "--on-existing", RESUME]


def _guide(index, flags, settings_file, outcome, root):
    """The child's ending, from its --outcome file and its real exit, the file's fields and the words the facade says of it."""
    command = [sys.executable, "-m", "perfrepair", "guide", *common_flags(index, settings_file, outcome), *flags]
    with subprocess.Popen(command, cwd=paths.code_root(), env=phase_env(index, root), start_new_session=True) as process, \
            Deadline(process, None, GUIDE_GRACE_SECONDS):
        code = process.wait()
    # a child a signal killed has -n; the facade ends as that signal would end it
    signum = signal_of(code)
    code = exit_of(INTERRUPTED, signum) if signum else code
    try:
        ending, fields = outcome_file.read(outcome, code)
    except InputError as refusal:
        # a file this build cannot read is one ending beside the child's exit: precedence decides, the line names what decided
        refused = ending_of(refusal)
        decided = precedence([refused, outcome_file.exited(code)])
        return decided, {}, str(refusal) if decided is refused else f"{decided.code or decided.kind} exit={decided.exit}: {refusal}"
    return ending, fields, _why(ending)


def _phase(phase, index, flags, settings_file, outcome, root):
    said(phase, "phase_started", f"guide {' '.join(flags)}")
    started = time.monotonic()
    try:
        return _guide(index, flags, settings_file, outcome, root)
    finally:
        elapsed(f"facade {phase}", started)


def _why(ending):
    return f"{ending.code or 'no_code'} exit={ending.exit}"


def _guided_runs(crypto, fields):
    return fields.get("deviceDone") and crypto.kind != INTERRUPTED


def said(phase, code, detail, level=None):
    """A facade line, `facade <phase>: <code>: <detail>`, at its code's level unless a level is given."""
    process_log.derive(process=f"facade {phase}").crypto_log(level, code, detail)


def run_phases(index, tree_document, root=None):
    """The exit precedence gives over the phases' endings: a signal, then a bug, then the first failure."""
    root = paths.code_root() if root is None else root
    with tempfile.TemporaryDirectory(prefix="facade-") as folder:
        folder = pathlib.Path(folder)
        settings_file = folder / "settings.json"
        settings_file.write_text(json.dumps(tree_document))
        crypto, fields, why = _phase("crypto", index, crypto_flags(index), settings_file, folder / "crypto.json", root)
        if not _guided_runs(crypto, fields):
            said("crypto", "crypto_failed", why)
            said("guided", "guided_not_run", "the crypto phase failed")
            return precedence([crypto, NOT_RUN]).exit
        if crypto.exit:
            said("crypto", "crypto_failed", f"{why}; the device stage is done, so guided runs")
        else:
            said("crypto", "crypto_ok", f"device {fields['device']}, run {fields['run']}")
        bind(pathlib.Path(fields["device"]))
        guided, _, guided_why = _phase("guided", index, guided_flags(fields), settings_file, folder / "guided.json", root)
        if guided.exit == 0:
            said("guided", "guided_ok", f"the guide's summary is in {fields['device']}")
        else:
            said("guided", "guided_stopped", guided_why)
        return precedence([crypto, guided]).exit
