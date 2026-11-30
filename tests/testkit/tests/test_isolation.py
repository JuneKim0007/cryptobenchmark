"""Each autouse isolation, and the fake pipeline's root, holds after a test's monkeypatch.undo(): the test cannot reach the real ones."""
import os
from pathlib import Path

import pytest

from cryptobench.shared.device import state
from testkit.fakes.pipeline import ROOT
from testkit.nogradle import testkit_nogradle as guard


def temporary(value, base):
    return Path(value).is_relative_to(base)


# row -> (read, holds(value, pytest's temporary base))
ROWS = {
    "home": (lambda: os.environ["HOME"], temporary),
    "xdg-state": (lambda: os.environ["XDG_STATE_HOME"], temporary),
    "xdg-cache": (lambda: os.environ["XDG_CACHE_HOME"], temporary),
    "cryptobench-root": (lambda: os.environ["CRYPTOBENCH_ROOT"], lambda value, _base: value == str(ROOT)),
    "host-free": (lambda: state.host_free(Path("/")), lambda value, _base: value == 100.0),
    "guard-first-on-pythonpath": (lambda: os.environ["PYTHONPATH"].split(os.pathsep)[0], lambda value, _base: value == guard.FOLDER),
    "guard-active": (lambda: guard.active, lambda value, _base: value is True),
}


@pytest.mark.parametrize("row", ROWS, ids=list(ROWS))
def test_an_isolation_holds_after_monkeypatch_undo(row, monkeypatch, fake_pipeline, tmp_path_factory):
    read, holds = ROWS[row]
    fake_pipeline()
    monkeypatch.setenv("UNRELATED", "1")
    monkeypatch.undo()
    assert holds(read(), tmp_path_factory.getbasetemp())
