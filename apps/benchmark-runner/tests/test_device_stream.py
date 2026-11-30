"""--stream on the device commands: the instrumentation status lines and the install's output are relayed while the tool runs, the collected output
decides as a captured run's does, and nothing is logged."""
import logging
import stat
import sys

import pytest

from cryptobench.shared.device import adb, timeouts
from cryptobench.shared.device.adb import Device, DeviceError
from cryptobench.shared.log.emit import EVENT_ATTR, LOGGER

INSTRUMENT = """#!{python}
import sys
print("INSTRUMENTATION_STATUS: test=measure[a]")
print("INSTRUMENTATION_STATUS: test=measure[a]")
print("INSTRUMENTATION_STATUS: other=x")
print("adb: a warning", file=sys.stderr)
print("OK (1 test)")
"""
INSTALL = "import sys\nprint('> Task :android:installRelease')\nprint('* What went wrong:', file=sys.stderr)\nprint('no device', file=sys.stderr)\nsys.exit(1)\n"


@pytest.fixture
def device(tmp_path, monkeypatch):
    fake = tmp_path / "adb"
    fake.write_text(INSTRUMENT.format(python=sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    phone = Device(tmp_path, True, False)
    phone.adb = fake
    relayed = []
    monkeypatch.setattr(adb, "relay", relayed.append)
    return phone, relayed


def test_a_streamed_instrumentation_relays_each_status_line_once_and_returns_its_whole_output(device, caplog):
    phone, relayed = device
    with caplog.at_level(logging.DEBUG, logger=LOGGER.name):
        output = phone.instrument("CryptoBenchmark")
    assert [line for line in relayed if line.startswith("  ")] == ["  INSTRUMENTATION_STATUS: test=measure[a]", "  OK (1 test)"]
    assert "adb: a warning" in relayed and len(relayed) == 3
    assert output.count("INSTRUMENTATION_STATUS: test=measure[a]") == 2 and "INSTRUMENTATION_STATUS: other=x" in output
    assert not [r for r in caplog.records if hasattr(r, EVENT_ATTR)]


def test_a_streamed_install_that_fails_relays_its_lines_and_words_the_failure_as_a_captured_one(device, monkeypatch):
    phone, relayed = device
    real = timeouts.streamed
    monkeypatch.setattr(adb.timeouts, "streamed", lambda step, command, out, err, **options: real(step, [sys.executable, "-c", INSTALL], out, err))
    monkeypatch.setattr(adb.gradle_runner, "relay", relayed.append)
    with pytest.raises(DeviceError, match="^install_failed: no device; check the device's storage"):
        phone.install()
    assert sorted(relayed) == ["* What went wrong:", "> Task :android:installRelease", "no device"]
