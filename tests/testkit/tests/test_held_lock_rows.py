"""held_lock holds the host's, a phone's or a folder's lock in a child until its block ends; the device rows are the states they name."""
import pytest

from cryptobench.shared import paths
from cryptobench.shared.results.lock import DeviceLock
from testkit.fakes import device_rows
from testkit.fakes.lock import held_lock


@pytest.mark.process
@pytest.mark.parametrize("key, lock", [("host", lambda _t: paths.host_lock()), ("56301AAAA00001", lambda _t: paths.phone_lock("56301AAAA00001")),
                                       (None, lambda t: paths.RunTree((t / "root").resolve()).lock)], ids=["host", "phone", "folder"])
def test_held_lock(key, lock, tmp_path):
    key = tmp_path / "root" if key is None else key
    with held_lock(key) as pid:
        assert DeviceLock.holder(lock(tmp_path)) == str(pid)
    assert DeviceLock.holder(lock(tmp_path)) is None


@pytest.mark.parametrize("row, ready, kind", [
    (device_rows.PIXEL, True, "physical"), (device_rows.EMU, True, "emulator"), (device_rows.SAMSUNG, False, None),
    (device_rows.OLD, True, "physical"), (device_rows.TV, True, "physical")], ids=["pixel", "emu", "samsung-unauthorized", "old", "tv"])
def test_device_rows(row, ready, kind):
    assert (row.ready, row.kind) == (ready, kind)
    assert row.note is None or row.note.startswith(f"unstable_id: {row.key}")
    assert (row.form == "tv") == (row is device_rows.TV)
