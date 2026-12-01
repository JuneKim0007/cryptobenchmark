"""Traces pulled after each case: kept across a process that removes the earlier ones, or a fresh pull from an empty folder."""
from pathlib import Path

import pytest

from cryptobench.stages.measurement.energy.session import EnergySession


class Phone:
    """A device where each case's process leaves only its own trace in the media folder."""
    media = "/media"

    def __init__(self):
        self.on_device = []

    def shell(self, _command):
        return "\n".join(self.on_device)

    def pull(self, remote, local):
        Path(local).write_text(remote)


# (fresh, the cases, a stale trace already pulled) -> the traces kept
@pytest.mark.parametrize("fresh, cases, stale, names", [
    (False, "abc", False, ["a.perfetto-trace", "b.perfetto-trace", "c.perfetto-trace"]),
    (True, "a", True, ["a.perfetto-trace"]),
], ids=["each-case-kept-when-a-process-removes-the-earlier", "a-fresh-pull-starts-from-an-empty-folder"])
def test_pull_traces(tmp_path, fresh, cases, stale, names):
    phone, into = Phone(), tmp_path / "traces"
    if stale:
        into.mkdir()
        (into / "old.perfetto-trace").write_text("x")
    session = EnergySession(phone)
    for case in cases:
        phone.on_device = [f"{case}.perfetto-trace"]
        pulled = session.pull_traces(into, fresh=fresh)
    assert pulled == len(names) and sorted(p.name for p in into.iterdir()) == names
