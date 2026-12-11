"""A kept run measured again in its folder: its files copied aside first and put back when the redo fails, so the run stays what its block
record names; a redo that succeeds drops the copy."""
import contextlib, pathlib, shutil, tempfile

from cryptobench.stages.measurement.session.blocks import run_paths

ASIDE_PREFIX = ".redo-"


@contextlib.contextmanager
def restored_on_failure(run, pass_folder):
    """The copy lies beside the pass folder, outside every run's files."""
    kept = run_paths(run, pass_folder)
    with tempfile.TemporaryDirectory(prefix=ASIDE_PREFIX, dir=pass_folder.parent) as aside:
        for path in kept:
            copied(run / path, pathlib.Path(aside) / path)
        try:
            yield
        except BaseException:
            for path in set(run_paths(run, pass_folder)) - set(kept):
                (run / path).unlink()
            for path in kept:
                copied(pathlib.Path(aside) / path, run / path)
            raise


def copied(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
