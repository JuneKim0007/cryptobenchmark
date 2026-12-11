"""The source seam: rails stays what it was; manafa through its real process, with a fake manafa on the path."""
import contextlib, json, os, pathlib, sys

import pytest
import yaml

import rails_run  # noqa: E402
from cryptobench.stages.measurement.energy import verdicts
from cryptobench.stages.measurement.energy.sources import SOURCES
from cryptobench.stages.measurement.energy.sources.rails_source import RailsSource
from cryptobench.stages.measurement.energy.sources.runner import Host, case_arguments
from cryptobench.shared.errors.failures import EnergyError  # noqa: E402
from cryptobench.shared.device.adb import DeviceError  # noqa: E402
from cryptobench.shared import paths  # noqa: E402

FAKE = pathlib.Path(__file__).parent / "fake_manafa"
GOLDEN = rails_run.FIXTURES / "rails_energy.json"


def test_rails_preflight_and_energy_write_the_recorded_bytes(tmp_path, monkeypatch):
    rails_run.install_fake_trace(monkeypatch)
    assert rails_run.run_preflight(tmp_path) == (rails_run.FIXTURES / "rails_preflight.yaml").read_text()
    document = json.loads(rails_run.run_energy(tmp_path))
    assert (document.pop("schemaVersion"), document.pop("source"), document.pop("kind")) == (4, "rails", "measured")
    assert json.dumps({"schemaVersion": 1} | document, indent=1) == GOLDEN.read_text()


def test_rails_records_the_idle_window_it_is_given_and_a_short_busy_one(tmp_path, monkeypatch):
    calls = []
    sessions = []

    class Recording(Host):
        def tool(self, script, *arguments):
            calls.append((script, *map(str, arguments)))

    class Session:
        def reading(self, *paths, busy=None):
            sessions.append((*paths, busy))

    skin = {"start": {"sensor": "VIRTUAL-SKIN", "celsius": 30.0}, "end": None}

    def held(record):
        sessions.append("held")
        record()
        return skin

    source = RailsSource(Recording("py"), 120)
    capability = source.preflight(Session(), tmp_path, True, held)
    folder = tmp_path / "energy-preflight"
    assert capability == tmp_path / "energy.yaml"
    assert sessions == ["held", (folder / "idle.pbtx", folder / "idle.pftrace", None), (folder / "busy.pbtx", folder / "busy.pftrace", 3)]
    assert "battery_poll_ms: 100 collect_power_rails: true" in (folder / "idle.pbtx").read_text()
    assert "duration_ms: 120000" in (folder / "idle.pbtx").read_text()
    assert "duration_ms: 3000" in (folder / "busy.pbtx").read_text()
    assert calls == [("preflight.py", str(folder / "idle.pftrace"), str(folder / "busy.pftrace"), "120", "3", str(capability),
                      "--accept-unresponsive", "--skin", json.dumps(skin))]
    calls.clear()
    assert source.idle_end(Session(), tmp_path, held) is True
    assert sessions[-2:] == ["held", (folder / "idle.pbtx", folder / "idle-end.pftrace", None)]
    assert calls == [("preflight.py", "--end", str(folder / "idle-end.pftrace"), "120", str(capability), "--skin", json.dumps(skin))]
    calls.clear()
    with source.window(None, tmp_path, {"dry"}, None):
        pass
    p, t = tmp_path / "p", tmp_path / "t"
    source.joules({"measured", "dry"}, "cap", p, "data", t, "calls", 5, "out", rails=[t / "rails.pftrace"])
    assert calls == [("energy.py", "--capability", "cap", "-o", "out", "--min-window-seconds", "5", "--prepared", str(p / "prepared.yaml"), "--benchmark-data", "data",
                      "--traces", str(t), "--rails-trace", str(t / "rails.pftrace"), "--dry-trace", str(t / "dry.pftrace"), "--dry-calls", "calls")]


def test_a_run_without_dry_passes_no_dry_calls():
    assert "--dry-calls" not in case_arguments({"measured"}, "c", pathlib.Path("s"), "d", pathlib.Path("t"), pathlib.Path("calls"), None, "o", [])


def manafa(monkeypatch, behaviour="", on_path=True, idle_seconds=0):
    monkeypatch.setenv("FAKE_MANAFA", behaviour)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(FAKE)] if on_path else []))
    return SOURCES["manafa"](Host(sys.executable), idle_seconds)


def run_window(source, folder):
    rails_run.inputs(folder)
    with source.window(None, folder, {"dry"}, None):
        pass
    source.joules({"measured", "dry"}, folder / "energy.yaml", folder, folder / "data.json", folder, folder / "calls.yaml",
                  None, folder / "energy.json", rails=[])
    return json.loads((folder / "energy.json").read_text())


def test_a_missing_manafa_is_one_coded_line(tmp_path, monkeypatch):
    source = manafa(monkeypatch, on_path=False)
    with pytest.raises(EnergyError) as window:
        source.window(None, tmp_path, {"dry"}, None).__enter__()
    assert str(window.value).startswith("manafa_missing: ") and "requirements-manafa.txt" in str(window.value) and "\n" not in str(window.value)
    with pytest.raises(EnergyError) as check:
        source.preflight(None, tmp_path, False, None)
    assert str(check.value).startswith("manafa_missing: ")
    assert yaml.safe_load((tmp_path / "energy.yaml").read_text())["started"] is False


def test_the_check_reports_what_it_got_and_never_reads_rails(tmp_path, monkeypatch, capsys):
    capability = manafa(monkeypatch, idle_seconds=0.02).preflight(None, tmp_path, False, None)
    document = yaml.safe_load(capability.read_text())
    assert (document["schemaVersion"], document["idleWindowSeconds"]) == (4, 0.02)
    assert (document["source"], document["kind"], document["started"], document["usable"]) == ("manafa", "estimated", True, True)
    assert document["cpuFrequencyEvents"] == 2 and document["batteryStatsEvents"] == 1 and document["joules"] > 0
    assert "railsPresent" not in document
    assert capsys.readouterr().out.startswith("manafa:    started, 2 cpu frequency events")


@pytest.mark.parametrize("behaviour, reason", [
    ("init=fails", "adb: no devices second line"), ("cover=none", "no_cpu_frequency_events"), ("battery=none", "no_batterystats"),
    ("stop=fails", "manafa_stop_failed: unable to pull trace file"), ("consumption=fails", "consumption_failed: no samples"),
    ("consumption=zero", "no_estimate: 0.0")])
def test_a_check_that_got_no_number_refuses_with_a_code(tmp_path, monkeypatch, behaviour, reason):
    with pytest.raises(EnergyError) as refused:
        manafa(monkeypatch, behaviour).preflight(None, tmp_path, False, None)
    assert str(refused.value) == f"manafa_cannot_start: {reason}"


def test_each_case_window_gets_its_own_estimate(tmp_path, monkeypatch):
    document = run_window(manafa(monkeypatch), tmp_path)
    assert (document["source"], document["kind"], document["powerProfile"]) == ("manafa", "estimated", "power_profile_probed.xml")
    assert "railsResponsive" not in document
    m1, d1 = document["cases"]["m1"], document["cases"]["d1"]
    assert m1["valid"] and m1["capture"] == "measured" and m1["operations"] == 120
    assert m1["joulesPerOperation"] == pytest.approx(m1["joules"] / 120)
    assert m1["netJoules"] is None and "rails" not in m1 and "polls" not in m1 and m1["components"] == {"cpu": m1["joules"]}
    assert d1["valid"] and d1["capture"] == "dry" and d1["operations"] == 77
    assert d1["joules"] != m1["joules"]


@pytest.mark.parametrize("behaviour, reason", [
    ("cover=0.000000001", "window_uncovered"), ("battery=none", "no_batterystats"), ("consumption=zero", "no_estimate: 0.0"),
    ("consumption=fails", "consumption_failed: no samples"), ("stop=fails", "manafa_stop_failed: unable to pull trace file")])
def test_a_window_without_a_number_is_not_measured_and_fills_none(tmp_path, monkeypatch, behaviour, reason):
    case = run_window(manafa(monkeypatch, behaviour), tmp_path)["cases"]["m1"]
    assert case["valid"] is False and case["invalid"] == [f"not_measured: {reason}"] and case["notMeasured"] == reason
    assert case["joules"] is None and case["joulesPerOperation"] is None and case["operations"] == 120


def test_manafa_s_energy_json_gives_the_host_its_lines_and_prints_none(tmp_path, monkeypatch, capsys):
    cases = run_window(manafa(monkeypatch, "cover=0.000000001"), tmp_path)["cases"]
    assert "energy_case_" not in capsys.readouterr().out
    assert verdicts.case_lines(cases) == [f"energy_case_invalid: {case}: not_measured: window_uncovered" for case in cases]


def test_a_run_that_fails_inside_the_window_stops_manafa_and_writes_nothing(tmp_path, monkeypatch):
    source = manafa(monkeypatch)
    with pytest.raises(ValueError):
        with source.window(None, tmp_path, {"dry"}, None):
            raise ValueError("the device run failed")
    assert source.process is None and not (tmp_path / "energy.json").exists()
    with pytest.raises(EnergyError, match="manafa_not_started"):
        source.joules({"measured"}, "c", tmp_path, "d", tmp_path, None, None, "o", rails=[])


def test_a_minimum_window_reaches_manafas_energy_py_as_text(tmp_path, monkeypatch):
    source = manafa(monkeypatch)
    rails_run.inputs(tmp_path)
    with source.window(None, tmp_path, {"dry"}, None):
        pass
    source.joules({"measured", "dry"}, tmp_path / "energy.yaml", tmp_path, tmp_path / "data.json", tmp_path, tmp_path / "calls.yaml",
                  5, tmp_path / "energy.json", rails=[])
    assert json.loads((tmp_path / "energy.json").read_text())["cases"]["m1"]["valid"]


def test_the_session_keeps_manafa_noise_out_of_its_answers(tmp_path, monkeypatch):
    run_window(manafa(monkeypatch), tmp_path)
    assert "noise on stdout from manafa" in (tmp_path / "manafa" / "manafa.log").read_text()


class Traced:
    """EnergySession's surface the rails window uses: traced around the process, then a pull."""

    def __init__(self, failing=()):
        self.calls, self.failing, self.device = [], failing, self

    @contextlib.contextmanager
    def traced(self, config, remote):
        self.calls.append(("traced", config.read_text(), remote))
        yield
        self.calls.append("stopped")

    def fetched(self, remote, local):
        self.calls.append(("fetched", remote, local))
        if "pull" in self.failing:
            raise DeviceError(f"adb pull {remote}: device offline")


def parsed(text):
    pb = pytest.importorskip("perfetto.protos.perfetto.trace.perfetto_trace_pb2")
    from google.protobuf import text_format
    return text_format.Parse(text, pb.TraceConfig())


def power_alone(config):
    """android.power's one buffer, which no other data source writes into."""
    buffers = [source.config.target_buffer for source in config.data_sources]
    assert all(b < len(config.buffers) for b in buffers)
    power = [source.config for source in config.data_sources if source.config.name == "android.power"]
    assert len(power) == 1 and buffers.count(power[0].target_buffer) == 1
    return power[0], config.buffers[power[0].target_buffer]


REMOTE = "/data/misc/perfetto-traces/rails.pftrace"


def its_own_session(text):
    """the measured window's config: android.power alone in its discard buffer, its state cleared."""
    config = parsed(text)
    assert [source.config.name for source in config.data_sources] == ["android.power"]
    power, buffer = power_alone(config)
    assert (power.android_power_config.battery_poll_ms, power.android_power_config.collect_power_rails) == (100, True)
    assert (buffer.size_kb, pb_name(buffer)) == (1024, "DISCARD")
    assert config.incremental_state_config.clear_period_ms == 250 and config.write_into_file


# (captures, the session's failing steps) -> the session's calls around the cases, or the refusal after it stopped
@pytest.mark.parametrize("captures, failing, raised, calls", [
    ({"measured"}, (), None, ["cases", "stopped", ("fetched", REMOTE, "traces/rails.pftrace")]),
    ({"dry"}, (), None, ["cases"]),
    ({"measured"}, ("pull",), (DeviceError, "adb pull"), ["cases", "stopped", ("fetched", REMOTE, "traces/rails.pftrace")]),
], ids=["measured-records-its-rails-in-a-session-of-their-own-and-pulls-after", "dry-starts-no-rails-session-its-pass-has-its-own",
        "a-failed-pull-raises-after-the-session-stopped"])
def test_the_rails_window(tmp_path, captures, failing, raised, calls):
    session = Traced(failing)
    with pytest.raises(raised[0], match=raised[1]) if raised else contextlib.nullcontext():
        with RailsSource(Host("py"), 120).window(session, tmp_path, captures, tmp_path / "traces/rails.pftrace"):
            session.calls.append("cases")
    started = [call for call in session.calls if call[0] == "traced"]
    rest = [call if call[0] != "fetched" else (call[0], call[1], call[2].relative_to(tmp_path).as_posix()) for call in session.calls
            if call[0] != "traced"]
    assert ([remote for _, _, remote in started], rest) == ([REMOTE] if "measured" in captures else [], calls)
    if started and not raised:
        its_own_session(started[0][1])


def pb_name(buffer):
    return type(buffer).FillPolicy.Name(buffer.fill_policy)


def test_the_preflight_readings_use_the_window_config_but_their_own_length(tmp_path):
    class Quiet(Host):
        def tool(self, *_arguments):
            pass

    class Readings:
        def reading(self, *_paths, busy=None):
            pass

    session, source = Traced(), RailsSource(Quiet("py"), 120)
    with source.window(session, tmp_path, {"measured"}, tmp_path / "traces/rails.pftrace"):
        pass
    source.preflight(Readings(), tmp_path, False, lambda record: record())
    window, idle = parsed(session.calls[0][1]), parsed((tmp_path / "energy-preflight/idle.pbtx").read_text())
    assert idle.duration_ms == 120_000 and window.duration_ms > idle.duration_ms
    idle.duration_ms = window.duration_ms
    assert idle == window


def test_the_dry_pass_config_gives_the_rails_their_own_discard_buffer_and_clears_their_state():
    config = parsed(paths.repo().energy_trace_config.read_text())
    power, buffer = power_alone(config)
    assert power.android_power_config.battery_poll_ms == 100 and pb_name(buffer) == "DISCARD"
    assert config.incremental_state_config.clear_period_ms == 250 and config.write_into_file
