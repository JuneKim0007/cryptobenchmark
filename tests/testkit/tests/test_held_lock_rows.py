"""held_lock holds the host's, a phone's or a folder's lock in a child until its block ends; refused_by is a child's refusal while it is held;
the device rows are the states they name."""
import os
import re

import pytest

from cryptobench.shared import paths
from cryptobench.shared.results.lock import DeviceLock
from testkit.fakes import device_rows
from testkit.fakes.lock import held_lock, refused_by


@pytest.mark.process
@pytest.mark.parametrize("key, lock", [("host", lambda _t: paths.host_lock()), ("56301AAAA00001", lambda _t: paths.phone_lock("56301AAAA00001")),
                                       (None, lambda t: paths.RunTree((t / "root").resolve()).lock)], ids=["host", "phone", "folder"])
def test_held_lock(key, lock, tmp_path):
    key = tmp_path / "root" if key is None else key
    with held_lock(key) as pid:
        assert DeviceLock.holder(lock(tmp_path)) == str(pid)
    assert DeviceLock.holder(lock(tmp_path)) is None


@pytest.mark.process
@pytest.mark.parametrize("held, expected", [(True, (1, r"InputError: device_busy: {folder} is in use by another run \(pid {pid}\)")),
                                            (False, (0, r"\A\Z"))], ids=["held", "free"])
def test_refused_by(held, expected, tmp_path):
    folder = tmp_path / "dev"
    outer = DeviceLock.take(folder) if held else None
    code, err = refused_by(folder)
    if outer:
        outer.release()
    assert code == expected[0] and re.search(expected[1].format(folder=re.escape(str(folder)), pid=os.getpid()), err), err


@pytest.mark.parametrize("row, ready, kind", [
    (device_rows.PIXEL, True, "physical"), (device_rows.EMU, True, "emulator"), (device_rows.SAMSUNG, False, None),
    (device_rows.OLD, True, "physical"), (device_rows.TV, True, "physical")], ids=["pixel", "emu", "samsung-unauthorized", "old", "tv"])
def test_device_rows(row, ready, kind):
    assert (row.ready, row.kind) == (ready, kind)
    assert row.note is None or row.note.startswith(f"unstable_id: {row.key}")
    assert (row.form == "tv") == (row is device_rows.TV)
