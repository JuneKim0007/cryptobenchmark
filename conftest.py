import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def user_home(tmp_path_factory, monkeypatch):
    """A failed run's early log goes under the user's home (~/Library/Logs, $XDG_STATE_HOME): a test's goes under a temporary one."""
    home = tmp_path_factory.mktemp("home")
    # matplotlib's font cache stays the real home's, or each test rebuilds it
    monkeypatch.setenv("MPLCONFIGDIR", os.environ.get("MPLCONFIGDIR") or str(Path.home() / ".matplotlib"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
