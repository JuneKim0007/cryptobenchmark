"""DeviceLock: holder() names only a live holder of the flock; a take is refused device_busy while another run holds the key, and
results_unwritable (exit 73) where its folder cannot be made."""
import os
import subprocess
import sys
from contextlib import nullcontext

import pytest

from cryptobench.shared import paths
from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.results.lock import DeviceLock
from testkit.fakes.lock import held_lock

PHONE = "56301AAAA00001"


def ended_pid():
    return subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("written, holder", [
    pytest.param(ended_pid, None, marks=pytest.mark.process), (lambda: str(os.getppid()), None), (None, None),
    pytest.param("held", "pid", marks=pytest.mark.process),
], ids=["pid-ended-is-free", "released-live-pid-is-free", "absent-is-free", "held-names-its-pid"])
def test_holder(written, holder):
    lock = paths.phone_lock(PHONE)
    if callable(written):
        lock.parent.mkdir(parents=True)
        lock.write_text(written())
    with held_lock(PHONE) if written == "held" else nullcontext() as held:
        assert DeviceLock.holder(lock) == (str(held) if holder == "pid" else holder)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes any folder")
@pytest.mark.parametrize("take, refused, exit", [
    ("unwritable", "results_unwritable: {root}: Permission denied; choose --results ", 73),
    pytest.param("held", f"device_busy: phone {PHONE} is in use by another run (pid {{pid}})", 75, marks=pytest.mark.process),
], ids=["results-root-unwritable-73", "held-phone-busy-75"])
def test_take_refused(take, refused, exit, tmp_path):
    root = tmp_path / "root"
    if take == "unwritable":
        tmp_path.chmod(0o500)
        try:
            with pytest.raises(InputError) as stopped:
                DeviceLock.take(root)
        finally:
            tmp_path.chmod(0o700)
        pid = None
    else:
        with held_lock(PHONE) as pid, pytest.raises(InputError) as stopped:
            DeviceLock.take_key(paths.phone_lock(PHONE), f"phone {PHONE}")
    assert str(stopped.value).startswith(refused.format(root=root, pid=pid)) and exit_of(stopped.value.code) == exit
