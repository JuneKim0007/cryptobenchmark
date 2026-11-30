"""SIGTERM and SIGHUP stop a run as Ctrl-C does: the case on the device is force-stopped, then the hooks are abandoned; the Interrupted
names its signal."""
import signal

import pytest

import pipeline
from cryptobench.shared.stop import child
from cryptobench.shared.stop.child import STOP_SIGNALS, Interrupted, stop_like_ctrl_c
from cryptobench.stages.measurement.session import measure as measure_session
from testkit.fakes.device import listed, UNGATED, Phone
from cryptobench.stages.measurement.validation.expectation import Expectation


@pytest.fixture
def restored():
    before = {stop: signal.getsignal(stop) for stop in STOP_SIGNALS}
    yield
    for stop, handler in before.items():
        signal.signal(stop, handler)


@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_stop_signal_during_a_case_force_stops_the_device_like_ctrl_c(tmp_path, monkeypatch, restored, name):
    if not hasattr(signal, name):
        pytest.skip(f"{name}: not on this platform")
    stop_like_ctrl_c()
    phone = Phone(tmp_path, cases=("a", "b"))
    measured = phone.instrument

    def signalled(test_class, *arguments, step="instrument"):
        if "b" in arguments:
            signal.raise_signal(getattr(signal, name))
        return measured(test_class, *arguments, step=step)
    monkeypatch.setattr(phone, "instrument", signalled)
    with pytest.raises(Interrupted) as stopped:
        measure_session.run_session(phone, measure_session.Plan("CryptoBenchmark", (), listed, **UNGATED, unit=tmp_path, expectation=Expectation(None, None)), 1, [], lambda _repetition: tmp_path / "benchmark", [])
    assert phone.log[-1] == "force-stop" and stopped.value.signum == getattr(signal, name)
    assert (tmp_path / "benchmark/cases/a.json").is_file()


def test_main_maps_the_stop_signals_before_reading_its_options(monkeypatch, restored):
    for stop in STOP_SIGNALS:
        signal.signal(stop, signal.SIG_DFL)

    def options():
        raise SystemExit(0)
    monkeypatch.setattr(pipeline, "parse_options", options)
    with pytest.raises(SystemExit):
        pipeline.main()
    assert STOP_SIGNALS and all(signal.getsignal(stop) is child.interrupt for stop in STOP_SIGNALS)
