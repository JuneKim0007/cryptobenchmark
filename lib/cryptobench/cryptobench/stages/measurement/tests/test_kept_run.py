"""A kept run's redo: the run back by rename when it fails, its copy dropped when it ends, a copy it could not drop reported, complete or not."""
import os

import pytest

from cryptobench.stages.measurement.session import kept_run

KEPT = {"cases/a.json": "a", "energy.json": "kept", "traces/a.perfetto-trace": "trace", "traces/rails.pftrace": "rails", "traces/dry.pftrace": "dry"}
# the contexts of killed redos, never exited
ENTERED = []


@pytest.fixture(autouse=True)
def ended():
    """A killed redo's context ends after its test, as a redo that succeeded, so no generator closes at the interpreter's exit."""
    yield
    while ENTERED:
        ENTERED.pop().__exit__(None, None, None)


def folder(tmp_path):
    pass_folder = tmp_path / "benchmark" / "energy"
    run = pass_folder / "process-1"
    for path, text in KEPT.items():
        (run / path).parent.mkdir(parents=True, exist_ok=True)
        (run / path).write_text(text)
    return run, pass_folder


def held(run):
    return {path.relative_to(run).as_posix(): path.read_text() for path in sorted(run.rglob("*")) if path.is_file()}


def redone(run):
    (run / "energy.json").unlink()
    (run / "energy.json").write_text("new")
    (run / "traces/rails-2.pftrace").write_text("rails 2")


def succeeds(run, pass_folder, _monkeypatch):
    with kept_run.restored_on_failure(run, pass_folder):
        redone(run)


def fails(run, pass_folder, _monkeypatch):
    with pytest.raises(RuntimeError), kept_run.restored_on_failure(run, pass_folder):
        redone(run)
        raise RuntimeError("conversion")


def stopped_twice(run, pass_folder, monkeypatch):
    def interrupted(*_arguments):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt), kept_run.restored_on_failure(run, pass_folder):
        redone(run)
        monkeypatch.setattr(kept_run.os, "replace", interrupted)
        raise KeyboardInterrupt


def cleanup_fails(run, pass_folder, monkeypatch):
    def refused(*_arguments):
        raise OSError("busy")
    with kept_run.restored_on_failure(run, pass_folder):
        redone(run)
        monkeypatch.setattr(kept_run.shutil, "rmtree", refused)


def backup_fails(run, pass_folder, monkeypatch):
    def refused(*_arguments):
        raise OSError("busy")
    monkeypatch.setattr(kept_run.shutil, "copy2", refused)
    monkeypatch.setattr(kept_run.shutil, "rmtree", refused)
    with pytest.raises(OSError), kept_run.restored_on_failure(run, pass_folder):
        pass


def entered(run, pass_folder):
    """A redo whose process is killed: its context never exits, so it stays referenced."""
    context = kept_run.restored_on_failure(run, pass_folder)
    context.__enter__()
    ENTERED.append(context)


def killed(run, pass_folder, _monkeypatch):
    entered(run, pass_folder)
    redone(run)


NEW = KEPT | {"energy.json": "new", "traces/rails-2.pftrace": "rails 2"}
WHOLE = KEPT | {kept_run.COMPLETE: ""}
# how the redo ends -> the run's files after it, the copy left (None when dropped), what the next run reports, reported at once
ENDS = [
    ("a-redo-that-succeeds-keeps-its-files-and-drops-the-copy", succeeds, NEW, None, None, False),
    ("a-redo-that-fails-is-renamed-back-and-drops-the-copy", fails, KEPT, None, None, False),
    ("a-second-interrupt-in-the-restore-keeps-the-copy", stopped_twice, KEPT | {"energy.json": "new"}, WHOLE, "a complete copy", False),
    ("a-killed-redo-keeps-the-copy", killed, NEW, WHOLE, "a complete copy", False),
    ("a-cleanup-that-fails-keeps-the-success-and-reports-the-copy", cleanup_fails, NEW, KEPT, "an incomplete copy", True),
    ("a-backup-that-fails-leaves-an-incomplete-copy-and-the-run-untouched", backup_fails, KEPT, {}, "an incomplete copy", False),
]


@pytest.mark.parametrize("end, files, copy, report, now", [row[1:] for row in ENDS], ids=[row[0] for row in ENDS])
def test_a_redo_leaves_the_run_whole_or_its_copy_reported(tmp_path, monkeypatch, capsys, end, files, copy, report, now):
    run, pass_folder = folder(tmp_path)
    end(run, pass_folder, monkeypatch)
    copies = list(pass_folder.parent.glob(kept_run.ASIDE_PREFIX + "*"))
    assert held(run) == files and [held(left) for left in copies] == ([] if copy is None else [copy])
    assert ("redo_copy_left: " in capsys.readouterr().out) == now
    kept_run.left([run], pass_folder)
    out = capsys.readouterr().out
    assert (f": {report} of " in out) if report else "redo_copy_left: " not in out


def test_the_copy_links_the_traces_and_copies_the_files_written_in_place(tmp_path):
    run, pass_folder = folder(tmp_path)
    entered(run, pass_folder)
    copy = next(pass_folder.parent.glob(kept_run.ASIDE_PREFIX + "*"))
    linked = {path for path in KEPT if os.stat(run / path).st_ino == os.stat(copy / path).st_ino}
    assert linked == {"traces/a.perfetto-trace", "traces/rails.pftrace"}
