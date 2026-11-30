"""A device run locks its phone by serial, whatever its results root; a second run on that phone is refused device_busy before it writes
anything. A blank serial gets an unstable_id notice and no phone lock. A host run locks the machine the same way."""
import pathlib
import types

import pytest

from cryptobench.shared import paths
from cryptobench.shared.device.adb import Device
from cryptobench.shared.errors.input_error import InputError
from test_pipeline_main import calls  # noqa: F401  (fixture)
from test_rerun_safety import Rerun
from testkit.fakes.lock import held_lock

SERIAL = "56301AAAA00001"


@pytest.mark.process
@pytest.mark.parametrize("run_serial, refused", [
    (SERIAL, rf"^device_busy: phone {SERIAL} is in use by another run \(pid {{pid}}\)"),
    ("56301BBBB00002", None),
    ("", None),
], ids=["same-phone-busy-on-any-root", "other-phone-runs", "blank-serial-runs-unlocked"])
def test_phone_lock(run_serial, refused, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANDROID_SERIAL", run_serial or SERIAL)
    with held_lock(SERIAL) as pid:
        rerun = Rerun(tmp_path, monkeypatch)
        rerun.root = tmp_path / "second"
        if not run_serial:
            monkeypatch.delenv("ANDROID_SERIAL")
            rerun.phone.serial = lambda: ""
        if refused:
            with pytest.raises(InputError, match=refused.format(pid=pid)):
                rerun()
            assert not rerun.root.exists()
        else:
            rerun()
    if refused:
        rerun()
    assert paths.finished(rerun.device)
    if not run_serial:
        assert "unstable_id: adb reports no serial for this device" in capsys.readouterr().out
        assert [p.name for p in (paths.user_cache() / "locks").rglob("*") if p.is_file()] == [paths.phone_lock(SERIAL).name]


@pytest.mark.process
@pytest.mark.parametrize("flags", [{"bench": True}, {}, {"check": True, "bench": True}, {"interop": "plan.yaml", "bench": True}],
                         ids=["bench", "plain", "check", "interop"])
def test_host_lock(calls, flags):
    with held_lock("host") as pid:
        with pytest.raises(InputError, match=rf"^device_busy: host is in use by another run \(pid {pid}\)"):
            calls(**flags)
        assert calls(identify=True) == ["global_config", "dependencies", "identify"]
    assert "warn_if_temp" in calls(**flags)


@pytest.mark.parametrize("named, answer, serial", [(SERIAL, "other", SERIAL), (None, f"{SERIAL}\n", SERIAL), (None, "unknown\n", ""), (None, "", "")],
                         ids=["android-serial-named", "get-serialno", "unknown-is-blank", "empty-is-blank"])
def test_serial(monkeypatch, named, answer, serial):
    if named:
        monkeypatch.setenv("ANDROID_SERIAL", named)
    else:
        monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    device = Device(pathlib.Path("."), False, False)
    monkeypatch.setattr(device, "run", lambda *arguments, **_: types.SimpleNamespace(stdout=answer) if arguments == ("get-serialno",) else None)
    assert device.serial() == serial
