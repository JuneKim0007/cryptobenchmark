import json

import pytest
import yaml

import energy, preflight, rails_run  # noqa: E402
from rails import counters  # noqa: E402
from rails.selection import Rails  # noqa: E402

SAMPLES = [(0, 0.0), (100, 1000.0), (200, 3000.0)]


def NO_IDLE(_start, _end):
    return 0.0


@pytest.mark.parametrize("read, value", [
    (lambda: counters.at(SAMPLES, 50), 500.0),
    (lambda: counters.between(SAMPLES, 50, 150), pytest.approx(1500.0)),
    (lambda: counters.between(SAMPLES, 50, 250), (ValueError, "uncovered")),
    (lambda: counters.between(SAMPLES, 150, 50), (counters.EmptyWindow, None)),
], ids=["at-interpolates-inside-a-poll", "between-interpolates", "a-window-outside-the-samples-refused", "end-before-start-is-empty-not-uncovered"])
def test_counters(read, value):
    if isinstance(value, tuple):
        with pytest.raises(value[0], match=value[1]):
            read()
        return
    assert read() == value


def rails_at(times_ms):
    return Rails({"a": [(int(t * 1e6), float(t)) for t in times_ms]}, {}, {})


def uneven(end_ms=7000):
    times, t = [], 0
    while t <= end_ms:
        times.append(t)
        t += (100, 100, 250)[len(times) % 3]
    return times


EVEN = rails_at(range(0, 7001, 100))


# (rails, start, end ns, idle, operations, minimum s) -> the window's fields once judged
@pytest.mark.parametrize("rails, end, idle, operations, minimum, fields", [
    (Rails({"a": SAMPLES, "b": SAMPLES}, {}, {}), 200, lambda a, b: 5.0 * (b - a), 4, 1e-6, {
        "joules": pytest.approx(6000 / 1e6), "netJoules": pytest.approx((6000 - 1000) / 1e6), "joulesPerOperation": pytest.approx(5000 / 1e6 / 4),
        "polls": 3, "shortWindow": True}),
    (EVEN, int(5.0 * 1e9), NO_IDLE, 1, 5, {"shortWindow": False}),
    (EVEN, int(4.95 * 1e9), NO_IDLE, 1, 5, {"shortWindow": True}),
    (EVEN, int(4.0 * 1e9), NO_IDLE, 1, None, {"shortWindow": False}),
    (rails_at(uneven()), int(6e9), NO_IDLE, 1, 5, {"valid": True, "shortWindow": False, "railsGap": False}),
    (rails_at([t for t in range(0, 7001, 100) if not 2000 < t < 3500]), int(6e9), NO_IDLE, 1, 5, {"invalid": ["rails_gap"]}),
    (Rails({"r": SAMPLES}, {}, {}), 200, NO_IDLE, 0, None, {"joulesPerOperation": None, "first_invalid": "no_operations"}),
], ids=["joules-net-of-idle-and-per-operation", "at-the-minimum-not-short", "under-the-minimum-short", "unsized-never-short",
        "uneven-polls-at-the-minimum-neither-short-nor-a-gap", "lost-polls-at-the-minimum-rails-gap-alone", "no-operations-never-valid"])
def test_window(rails, end, idle, operations, minimum, fields):
    result = energy.judge(energy.window(rails, 0, end, idle, operations, minimum), True)
    result["first_invalid"] = (result.get("invalid") or [None])[0]
    assert {key: result[key] for key in fields} == fields


FLAT, HOT, NONE = Rails({"r": [(0, 0.0), (10, 1500.0)]}, {}, {}), Rails({"r": [(0, 0.0), (10, 6000.0)]}, {}, {}), Rails({}, {}, {})


def spanning(seconds, microjoules):
    return Rails({"r": [(0, 0.0), (int(seconds * 1e9), microjoules)]}, {}, {})


# (idle rails, busy rails, idle s, busy s, skin) -> energy.yaml's capability fields
@pytest.mark.parametrize("idle, busy, idle_s, busy_s, skin, fields", [
    (FLAT, FLAT, 2, 2, (), {"railsResponsive": False}),
    (FLAT, HOT, 2, 2, (), {"railsResponsive": True}),
    (NONE, NONE, 2, 2, (), {"railsPresent": False}),
    (spanning(40, 40000.0), spanning(3, 6000.0), 40, 3, (), {"railsResponsive": True, "idleWindowSeconds": 40, "busyWindowSeconds": 3,
                                                             "idleSpanSeconds": 40.0, "idleMicrowatts": pytest.approx(1000.0)}),
    (spanning(40, 40000.0), spanning(6, 6000.0), 40, 3, (), {"railsResponsive": False}),
    (spanning(100, 50000.0), spanning(3, 9e6), 120, 3, ({"start": None, "end": None},), {
        "idleSpanSeconds": 100.0, "idleMicrowatts": 500.0, "idleSkin": {"start": None, "end": None}}),
], ids=["flat-rails-unresponsive", "load-responds", "no-rails-absent", "power-over-the-covered-spans", "busy-span-longer-than-asked-unresponsive",
        "idle-power-over-the-sampled-span-not-the-configured"])
def test_capability(idle, busy, idle_s, busy_s, skin, fields):
    document = preflight.capability(idle, busy, idle_s, busy_s, False, *skin)
    assert {key: document[key] for key in fields} == fields


def energy_with(folder, edit):
    out = folder / "energy.json"
    arguments = rails_run.arguments(folder, out)
    capability = folder / "energy.yaml"
    capability.write_text(edit(capability.read_text()))
    energy.main(arguments)
    return json.loads(out.read_text())["cases"]


def test_measured_and_dry_subtract_the_one_idle_power_of_the_idle_window(tmp_path, monkeypatch):
    rails_run.install_fake_trace(monkeypatch)
    narrow = energy_with(tmp_path, lambda text: text)
    wide = energy_with(tmp_path, lambda text: text.replace("idleMicrowatts: 1000.0", "idleMicrowatts: 500.0"))
    for case in ("m1", "d1"):
        idle = narrow[case]["joules"] - narrow[case]["netJoules"]
        assert wide[case]["joules"] - wide[case]["netJoules"] == pytest.approx(idle / 2)


def test_an_energy_yaml_of_another_schema_is_refused(tmp_path, monkeypatch):
    rails_run.install_fake_trace(monkeypatch)
    with pytest.raises(SystemExit, match="unsupported_schema_version: energy.yaml: 3, this build reads 4"):
        energy_with(tmp_path, lambda text: text.replace("schemaVersion: 4", "schemaVersion: 3"))


START = {"idleMicrowatts": 1000.0, "idleBoottimeNs": 1000}
END = {"idleEndMicrowatts": 2000.0, "idleEndBoottimeNs": 3000}


# 1e-6 uJ/ns at 1000 ns, 2e-6 at 3000 ns: the window 1500..2500 is centred on 2000, 1.5e-6 uJ/ns over 1000 ns
@pytest.mark.parametrize("capability, baseline, windows", [
    (START | END, "interpolated", {(1500, 2500): 1.5e-3, (1000, 1010): 1e-6 * (1 + 5 / 2000) * 10}),
    (START, "idle_start_only", {(1500, 2500): 1e-3}),
    (START | END | {"idleEndBoottimeNs": None}, "idle_start_only", {(1500, 2500): 1e-3}),
    (START | END | {"idleEndBoottimeNs": 1000}, "idle_start_only", {(1500, 2500): 1e-3}),
], ids=["the-line-between-start-and-end-at-each-midpoint", "no-end-reading", "an-end-without-its-time", "an-end-at-the-start-time"])
def test_idle_of(capability, baseline, windows):
    idle, found = energy.idle_of(capability)
    assert found == baseline and {window: idle(*window) for window in windows} == {w: pytest.approx(j) for w, j in windows.items()}


def test_the_end_reading_joins_energy_yaml_with_its_time_the_drift_and_the_skin(tmp_path, monkeypatch, capsys):
    rails_run.install_fake_trace(monkeypatch)
    rails_run.inputs(tmp_path)
    skin = {"start": {"sensor": "VIRTUAL-SKIN", "celsius": 31.5}, "end": {"sensor": "VIRTUAL-SKIN", "celsius": 31.9}}
    rails_run.run_end(tmp_path, skin=("--skin", json.dumps(skin)))
    document = yaml.safe_load((tmp_path / "energy.yaml").read_text())
    assert (document["idleEndMicrojoules"], document["idleEndWindowSeconds"], document["idleEndBoottimeNs"]) == (19750.0, 3.0, 4950)
    # the fake rails span 1000..8900 ns: the power is over that span, not over the 3 s asked for
    assert document["idleEndSpanSeconds"] == pytest.approx(7.9e-6)
    assert document["idleEndMicrowatts"] == pytest.approx(19750 / 7.9e-6)
    assert document["idleDriftPercent"] == pytest.approx((19750 / 7.9e-6 / 1000 - 1) * 100)
    assert document["idleEndSkin"] == skin
    assert "skin 31.5 C -> 31.9 C (VIRTUAL-SKIN)" in capsys.readouterr().out


def test_an_end_trace_without_rails_is_refused_and_energy_yaml_is_kept(tmp_path, monkeypatch):
    rails_run.install_fake_trace(monkeypatch)
    rails_run.inputs(tmp_path)
    before = (tmp_path / "energy.yaml").read_text()
    with pytest.raises(SystemExit, match="no_rails"):
        preflight.ended(yaml.safe_load(before), Rails({}, {}, {}), 3.0)
    assert (tmp_path / "energy.yaml").read_text() == before


def test_measured_and_dry_read_the_same_interpolated_idle(tmp_path, monkeypatch):
    rails_run.install_fake_trace(monkeypatch)
    out = tmp_path / "energy.json"
    arguments = rails_run.arguments(tmp_path, out)
    rails_run.run_end(tmp_path)
    energy.main(arguments)
    document = json.loads(out.read_text())
    assert document["idleBaseline"] == "interpolated"
    idle, _ = energy.idle_of(yaml.safe_load((tmp_path / "energy.yaml").read_text()))
    for case, (start, end) in (("m1", (1500, 5500)), ("d1", (2000, 7000))):
        assert document["cases"][case]["idleJoules"] == pytest.approx(idle(start, end) / 1e6)
        assert document["cases"][case]["joules"] - document["cases"][case]["netJoules"] == pytest.approx(idle(start, end) / 1e6)


def _benchmark(case, trace, runs=1):
    return {"name": f"measure[{case}]", "repeatIterations": 10, "metrics": {"timeNs": {"runs": [1] * runs}},
            "profilerOutputs": [{"type": "PerfettoTrace", "filename": trace}]}


def phase(start, end):
    return {"start": start, "end": end, "runs": [(0, start, end)], "sleeps": []}


class SuspendedDeviceTrace:
    """Phase slices on MONOTONIC, rails on BOOTTIME, 1000 ns apart: a device that has slept."""

    def timed_phases(self):
        return [phase(100, 200)]

    def boot_minus_monotonic(self):
        return 1000

    def rails(self):
        return Rails({"r": [(t, float(t)) for t in range(1000, 1300, 10)]}, {}, {})

    def rails_loss(self):
        return {"railsPacketsSkipped": 0, "railsChunksDiscarded": 0}

    def close(self):
        pass




class RailsStopEarlyTrace(SuspendedDeviceTrace):
    """The rail capture ended before the timed phase did (seen on a device)."""

    def rails(self):
        return Rails({"r": [(t, float(t)) for t in range(1000, 1150, 10)]}, {}, {})


@pytest.mark.parametrize("trace, runs, fields, judged", [
    (SuspendedDeviceTrace(), 2, {"windowSeconds": pytest.approx(100 / 1e9), "joules": pytest.approx(100 / 1e6), "clockOffsetNs": 1000}, {}),
    (RailsStopEarlyTrace(), 1, {"joulesPerOperation": None}, {"invalid": ["window_uncovered"]}),
], ids=["moved-onto-the-rails-clock", "a-phase-past-the-last-rail-one-invalid-case-not-a-failed-run"])
def test_one_measured_case(tmp_path, trace, runs, fields, judged):
    data = tmp_path / "data.json"
    data.write_text(json.dumps({"benchmarks": [_benchmark("c1", "c1.trace", runs)]}))
    prepared = tmp_path / "prepared.yaml"
    prepared.write_text("cases: [{id: c1, harness: {energy: {capture: measured}}}]\n")
    (tmp_path / "c1.trace").write_text("")
    (tmp_path / "rails.pftrace").write_text("")
    result = energy.measured_cases(data, prepared, tmp_path, [tmp_path / "rails.pftrace"], NO_IDLE, lambda path: trace)["c1"]
    assert {key: result[key] for key in fields} == fields
    assert {key: energy.judge(result, True)[key] for key in judged} == judged


class Rows(list):
    pass


class SnapshotProcessor:
    """The first snapshot holds only BOOTTIME; the second holds both clocks."""

    def query(self, sql):
        row = type("R", (), {})
        r = row(); r.offset = 700
        return Rows([r]) if "BOOTTIME" in sql and "MONOTONIC" in sql and "join" in sql else Rows()


def test_the_offset_comes_from_the_first_snapshot_with_both_clocks():
    pytest.importorskip("perfetto")
    from rails.trace import Trace
    trace = Trace.__new__(Trace)
    trace.processor = SnapshotProcessor()
    assert trace.boot_minus_monotonic() == 700


class Phases(SuspendedDeviceTrace):

    def __init__(self, phases=((100, 200),), offset=1000, rails=None):
        self.phases, self.offset, self.rail_samples = [phase(*p) if isinstance(p, tuple) else p for p in phases], offset, rails

    def timed_phases(self):
        return self.phases

    def boot_minus_monotonic(self):
        return self.offset

    def rails(self):
        return super().rails() if self.rail_samples is None else self.rail_samples


class Broken(SuspendedDeviceTrace):

    def timed_phases(self):
        raise RuntimeError("truncated\ntrace")


@pytest.mark.parametrize("trace, reason", [
    (None, "trace_not_pulled"),
    (Phases(phases=[]), "timed_phases: 0"),
    (Phases(phases=[(100, 200), (300, 400)]), "timed_phases: 2"),
    (Phases(offset=None), "no_clock_snapshot"),
    (Phases(phases=[(200, 100)]), "empty_window"),
    (Phases(phases=[{"start": 100, "end": 200, "runs": [], "sleeps": []}]), "no_measurement_slices"),
    (Broken(), "trace_unreadable: truncated trace"),
], ids=["not-pulled", "no-timed-phase", "two-timed-phases", "no-clock-snapshot", "empty-window", "no-measurement-slices", "unreadable"])
def test_one_bad_measured_case_is_its_own_invalid_reason_and_the_others_still_measure(tmp_path, trace, reason):
    data = tmp_path / "data.json"
    data.write_text(json.dumps({"benchmarks": [_benchmark("bad", "bad.trace"), _benchmark("good", "good.trace", runs=2)]}))
    prepared = tmp_path / "prepared.yaml"
    prepared.write_text("run: {harness: {energy: {capture: measured}}}\ncases: [{id: bad}, {id: good}]\n")
    (tmp_path / "good.trace").write_text("")
    if trace is not None:
        (tmp_path / "bad.trace").write_text("")
    (tmp_path / "rails.pftrace").write_text("")
    traces = {"good.trace": SuspendedDeviceTrace(), "bad.trace": trace, "rails.pftrace": SuspendedDeviceTrace()}
    cases = energy.measured_cases(data, prepared, tmp_path, [tmp_path / "rails.pftrace"], NO_IDLE, lambda path: traces[path.name])
    bad, good = (energy.judge(cases[c], True) for c in ("bad", "good"))
    assert bad["invalid"] == [reason] and bad["joulesPerOperation"] is None and bad["operations"] == 10
    assert good["joulesPerOperation"] is not None and good["operations"] == 20 and "notMeasured" not in good


class Dry(SuspendedDeviceTrace):
    def __init__(self, markers):
        self.found = markers

    def markers(self):
        return self.found


@pytest.mark.parametrize("markers, calls, judged", [
    ({"lost": (1000, 1200), "kept": (1000, 1200)}, "kept: 5\n", {"lost": ["no_call_count"], "kept": "measured"}),
    ({}, "", {}),
], ids=["a-marker-without-a-call-count-invalid-the-other-measures", "an-empty-energy-dry-file-no-call-counts"])
def test_dry_cases(tmp_path, markers, calls, judged):
    (tmp_path / "calls.yaml").write_text(calls)
    cases = energy.dry_cases(tmp_path / "dry.pftrace", tmp_path / "calls.yaml", NO_IDLE, lambda path: Dry(markers))
    assert {case: "measured" if result["joulesPerOperation"] is not None else energy.judge(result, True)["invalid"]
            for case, result in cases.items()} == judged


class JetpackOnly(SuspendedDeviceTrace):
    """Jetpack's trace: the window and the clock offset; its rails are never read."""

    def rails(self):
        raise AssertionError("rails read from Jetpack's trace")


class RailsOnly(SuspendedDeviceTrace):

    def __init__(self, rails=None, failing=False):
        self.rail_samples, self.failing = rails, failing

    def timed_phases(self):
        raise AssertionError("the window read from the rails trace")

    def rails(self):
        if self.failing:
            raise RuntimeError("truncated rails trace")
        return super().rails() if self.rail_samples is None else self.rail_samples

    def rails_loss(self):
        return {"railsPacketsSkipped": 3, "railsChunksDiscarded": 0}


def two_traces(tmp_path, rails_trace, pulled=True):
    data = tmp_path / "data.json"
    data.write_text(json.dumps({"benchmarks": [_benchmark("c1", "c1.trace"), _benchmark("c2", "c2.trace", runs=2)]}))
    prepared = tmp_path / "prepared.yaml"
    prepared.write_text("run: {harness: {energy: {capture: measured}}}\ncases: [{id: c1}, {id: c2}]\n")
    for name in ("c1.trace", "c2.trace") + (("rails.pftrace",) if pulled else ()):
        (tmp_path / name).write_text("")
    traces = {"c1.trace": JetpackOnly(), "c2.trace": JetpackOnly(), "rails.pftrace": rails_trace}
    cases = energy.measured_cases(data, prepared, tmp_path, [tmp_path / "rails.pftrace"], NO_IDLE, lambda path: traces[path.name])
    return {c: energy.judge(r, True) for c, r in cases.items()}


ABSENT = "absent"
MEASURED = {"notMeasured": ABSENT, "clockOffsetNs": 1000, "railsPacketsSkipped": 3}


def without(reason):
    return {"invalid": [reason], "joules": None}


@pytest.mark.parametrize("rails_trace, pulled, fields", [
    (RailsOnly(), True, {"c1": MEASURED | {"joules": pytest.approx(100 / 1e6)}, "c2": MEASURED}),
    (RailsOnly(), False, {"c1": without("trace_not_pulled"), "c2": without("trace_not_pulled")}),
    (RailsOnly(rails=Rails({}, {}, {})), True, {"c1": without("no_rails"), "c2": without("no_rails")}),
    (RailsOnly(failing=True), True, {"c1": without("trace_unreadable: truncated rails trace"), "c2": without("trace_unreadable: truncated rails trace")}),
], ids=["window-and-offset-from-jetpack-rails-from-the-rails-trace", "rails-not-pulled", "no-rails", "rails-unreadable"])
def test_two_traces(tmp_path, rails_trace, pulled, fields):
    cases = two_traces(tmp_path, rails_trace, pulled)
    assert {case: {key: cases[case].get(key, ABSENT) for key in want} for case, want in fields.items()} == fields


def test_skipped_rail_packets_are_one_coded_line_per_capture(capsys):
    case = lambda capture, skipped: {"capture": capture, "railsPacketsSkipped": skipped, "valid": True}
    energy.report_cases({"m1": case("measured", 5), "m2": case("measured", 5), "d1": case("dry", 0) | {"railsChunksDiscarded": 2}})
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("rails_")]
    assert lines == ["rails_packets_skipped: measured: the trace reader skipped 5 rail packets after a dropped packet; a window across the loss is rails_gap",
                     "rails_buffer_full: dry: the rails buffer discarded 2 chunks and took no more rails; every window after that is rails_buffer_full"]


FIRST, SECOND = Rails({"r": [(0, 0.0), (100, 10.0)]}, {}, {}), Rails({"r": [(200, 0.0), (300, 10.0)]}, {}, {})
# (the rails sessions, a case's window) -> the session it is cut from
COVERING = [
    ("the-first-session-covers-it", [FIRST, SECOND], (10, 90), 0),
    ("a-window-of-the-later-session-is-cut-from-it", [FIRST, SECOND], (210, 290), 1),
    ("between-the-sessions-the-first-says-why-not", [FIRST, SECOND], (150, 160), 0),
    ("an-unread-session-is-passed-over", [energy.NotMeasured("trace_not_pulled"), SECOND], (210, 290), 1),
]


@pytest.mark.parametrize("sessions, span, chosen", [row[1:] for row in COVERING], ids=[row[0] for row in COVERING])
def test_a_case_window_is_cut_from_the_rails_session_that_covers_it(sessions, span, chosen):
    windows = [(rails, {"session": n}) for n, rails in enumerate(sessions)]
    assert energy.covering(windows, *span) == windows[chosen]


class Phased(JetpackOnly):
    def __init__(self, start, end):
        self.span = (start, end)

    def timed_phases(self):
        return [phase(*self.span)]


def test_a_folder_measured_again_cuts_each_case_from_the_rails_file_of_its_session(tmp_path):
    data = tmp_path / "data.json"
    data.write_text(json.dumps({"benchmarks": [_benchmark("c1", "c1.trace"), _benchmark("c2", "c2.trace")]}))
    prepared = tmp_path / "prepared.yaml"
    prepared.write_text("run: {harness: {energy: {capture: measured}}}\ncases: [{id: c1}, {id: c2}]\n")
    traces = {"c1.trace": Phased(100, 200), "c2.trace": Phased(4100, 4200),
              "rails.pftrace": RailsOnly(Rails({"r": [(t, float(t)) for t in range(1000, 1300, 10)]}, {}, {})),
              "rails-2.pftrace": RailsOnly(Rails({"r": [(t, 2.0 * t) for t in range(5000, 5300, 10)]}, {}, {}))}
    for name in traces:
        (tmp_path / name).write_text("")
    cases = energy.measured_cases(data, prepared, tmp_path, [tmp_path / "rails.pftrace", tmp_path / "rails-2.pftrace"], NO_IDLE,
                                  lambda path: traces[path.name])
    judged = {case: energy.judge(result, True) for case, result in cases.items()}
    assert {case: (result["joules"], result["invalid"]) for case, result in judged.items()} == {
        "c1": (pytest.approx(100 / 1e6), []), "c2": (pytest.approx(200 / 1e6), [])}
