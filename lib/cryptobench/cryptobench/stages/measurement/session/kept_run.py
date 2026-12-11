"""A kept run measured again in its folder: its files held in a copy beside the pass folder first and renamed back when the redo fails, so
the run stays what its block record names; a redo that succeeds drops the copy, and a copy a redo left is reported by every later run,
complete or not by the marker its finished backup wrote."""
import contextlib, fnmatch, os, pathlib, shutil, tempfile

from cryptobench.shared import paths
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.stages.measurement.session.blocks import run_paths

ASIDE_PREFIX = ".redo-"
COMPLETE = ".backup-complete"
# written only under a new name and dropped by unlink, so the copy shares their bytes: a hard link
LINKED = (f"{paths.TRACES}/*.perfetto-trace", f"{paths.TRACES}/{paths.RAILS_PATTERN}")


def prefix(run, pass_folder):
    return ASIDE_PREFIX + "-".join(run.relative_to(pass_folder.parent).parts) + "."


def left(runs, pass_folder):
    """redo_copy_left per copy of runs a redo did not remove: it was stopped or killed before its files were back or its copy dropped."""
    for run in runs:
        for copy in sorted(pass_folder.parent.glob(prefix(run, pass_folder) + "*")):
            reported(copy, f"a complete copy of {run}'s files before a redo that did not finish; compare them with the run" if
                     (copy / COMPLETE).is_file() else f"an incomplete copy of {run}'s files; the run does not depend on it")


def reported(copy, detail):
    process_log.coded(f"redo_copy_left: {copy}: {detail}, then remove it by hand")


@contextlib.contextmanager
def restored_on_failure(run, pass_folder):
    kept = run_paths(run, pass_folder)
    aside = pathlib.Path(tempfile.mkdtemp(prefix=prefix(run, pass_folder), dir=pass_folder.parent))
    try:
        for path in kept:
            held(run / path, aside / path, any(fnmatch.fnmatch(path, pattern) for pattern in LINKED))
        (aside / COMPLETE).touch()
    except BaseException:
        shutil.rmtree(aside)
        raise
    try:
        yield
    except BaseException:
        for path in set(run_paths(run, pass_folder)) - set(kept):
            (run / path).unlink()
        for path in kept:
            (run / path).parent.mkdir(parents=True, exist_ok=True)
            os.replace(aside / path, run / path)
        shutil.rmtree(aside)
        raise
    try:
        (aside / COMPLETE).unlink()
        shutil.rmtree(aside)
    except OSError as error:
        reported(aside, f"a redo of {run} succeeded but could not remove its copy ({error})")


def held(source, target, linked):
    target.parent.mkdir(parents=True, exist_ok=True)
    os.link(source, target) if linked else shutil.copy2(source, target)
