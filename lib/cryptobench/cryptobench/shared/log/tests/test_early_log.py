"""A failed run that named no folder keeps its log in the user's log folder; a usage refusal keeps none; a joined child writes its own."""
import os
from pathlib import Path

import pytest

from cryptobench.shared import paths
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log


def run(raised=None, outcome="failed"):
    log_attach.attach(log_attach.LIBRARY_ROOT, ())
    try:
        with log_attach.command_run() as command:
            process_log.coded("device_lost: before any folder")
            command.outcome = outcome
            if raised is not None:
                raise raised
    finally:
        log_attach.SINK.close()


def kept():
    root = paths.user_logs()
    return sorted(root.iterdir()) if root.is_dir() else []


def test_a_failure_before_any_folder_keeps_its_log_in_the_user_log_folder(capsys):
    run()
    [folder] = kept()
    text = (folder / paths.UNIT_CRYPTO_LOG).read_text()
    assert "device_lost: before any folder" in text and f"early_log: no results folder was named; this run's log is in {folder}" in text
    assert "early_log" not in capsys.readouterr().out


@pytest.mark.parametrize("raised, outcome, folders", [
    (SystemExit(69), "failed", 1),
    (SystemExit(2), "failed", 0),
    (SystemExit(0), "failed", 0),
    (SystemExit(None), "failed", 0),
    (None, "ok", 0),
], ids=["fail-exit", "usage", "help-or-all-skipped-exit-0", "bare-exit", "finished"])
def test_only_a_non_usage_failure_keeps_a_log(raised, outcome, folders):
    if raised is None:
        run(outcome=outcome)
    else:
        with pytest.raises(SystemExit):
            run(raised, outcome)
    assert len(kept()) == folders


def test_an_unwritable_log_folder_is_log_unwritable_and_the_run_goes_on(monkeypatch, capsys, tmp_path):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(log_attach, "user_logs", lambda: tmp_path / "file" / "logs")
    run()
    assert capsys.readouterr().err.startswith("warning: log_unwritable: ")


def test_the_folder_is_the_platform_s(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    assert paths.user_logs() == Path(os.environ["XDG_STATE_HOME"]) / "cryptobench/log"
    monkeypatch.setattr("sys.platform", "darwin")
    assert paths.user_logs() == Path(os.environ["HOME"]) / "Library/Logs/cryptobench"
