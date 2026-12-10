"""A rails trace with a dropped packet, built with perfetto's protos and read by trace_processor: skipped packets, recovery at a clear, rails_gap."""
import pytest

import energy  # noqa: E402

pb = pytest.importorskip("perfetto.protos.perfetto.trace.perfetto_trace_pb2")
CLEARED, NEEDS = 1, 2
RAILS = ("RAIL_A", "RAIL_B")


def no_idle(_start, _end):
    return 0.0


def written(folder, drop_ms, clear_ms=None, end_ms=4000, discarded=0, power_buffer=None, start_ms=1000):
    """Rail packets every 100 ms on one sequence, as android.power writes them; after the drop only a clear brings the descriptors back."""
    trace = pb.Trace()
    if power_buffer is not None:
        config = trace.packet.add()
        config.trusted_packet_sequence_id = 1
        for _ in range(power_buffer + 1):
            config.trace_config.buffers.add().size_kb = 1024
        config.trace_config.data_sources.add().config.name = "linux.ftrace"
        power = config.trace_config.data_sources.add().config
        power.name, power.target_buffer = "android.power", power_buffer

    def packet(ms, flags, dropped=False):
        p = trace.packet.add()
        p.trusted_packet_sequence_id, p.timestamp, p.sequence_flags = 7, ms * 1_000_000, flags
        if dropped:
            p.previous_packet_dropped = 1
        if flags & CLEARED:
            for index, name in enumerate(RAILS):
                d = p.power_rails.rail_descriptor.add()
                d.index, d.rail_name, d.subsys_name, d.sampling_rate = index, name, "CPU", 10
        for index in range(len(RAILS)):
            e = p.power_rails.energy_data.add()
            e.index, e.timestamp_ms, e.energy = index, ms, ms * (index + 1)
    for ms in range(start_ms, end_ms, 100):
        packet(ms, CLEARED | NEEDS if ms in (start_ms, clear_ms) else NEEDS, dropped=ms == drop_ms)
    if discarded or power_buffer is not None:
        stats = trace.packet.add()
        stats.trusted_packet_sequence_id, stats.timestamp = 1, end_ms * 1_000_000
        for index in range((power_buffer or 0) + 1):
            stats.trace_stats.buffer_stats.add().chunks_discarded = discarded if index == (power_buffer or 0) else 7
    path = folder / "rails.pftrace"
    path.write_bytes(trace.SerializeToString())
    return path


def read(path):
    from rails.trace import Trace
    trace = Trace(path)
    try:
        return trace.rails(), trace.rails_loss()["railsPacketsSkipped"]
    finally:
        trace.close()


def ns(ms):
    return ms * 1_000_000


DROP_CLEAR = {"drop_ms": 2000, "clear_ms": 2500}


# (the trace written, a window in ms or None) -> the rails read, the window's fields or its refusal
@pytest.mark.parametrize("trace, window, expect", [
    ({"drop_ms": 2000}, (2500, 3500), {"skipped": 20, "last": ns(1900), "raises": "window_uncovered"}),
    (DROP_CLEAR, None, {"skipped": 5, "tracks": list(RAILS), "around_the_clear": [ns(1900), ns(2500)]}),
    (DROP_CLEAR, (2200, 3500), {"railsGap": True, "invalid": ["rails_gap"]}),
    (DROP_CLEAR, (1000, 3900), {"valid": True, "widestGapSeconds": pytest.approx(0.6), "joules": pytest.approx((2900 + 5800) / 1e6)}),
    ({"drop_ms": 2000, "clear_ms": 3200, "end_ms": 5500}, (1500, 4800), {"invalid": ["rails_gap"], "widestGapSeconds": pytest.approx(1.3)}),
], ids=["without-a-clear-every-packet-after-the-drop-skipped-the-window-after-uncovered", "a-clear-brings-the-rails-back-on-the-same-tracks",
        "a-window-edge-inside-the-lost-polls-is-rails-gap", "a-gap-under-a-second-keeps-the-joules-and-the-case-valid",
        "a-gap-over-a-second-is-rails-gap"])
def test_a_dropped_packet(tmp_path, trace, window, expect):
    rails, skipped = read(written(tmp_path, **trace))
    found = {"skipped": skipped, "last": max(t for t, _ in rails.summed["RAIL_A"]), "tracks": sorted(rails.summed),
             "around_the_clear": [t for t, _ in rails.summed["RAIL_A"]][9:11]}
    if "raises" in expect:
        with pytest.raises(energy.NotMeasured, match=expect["raises"]):
            energy.window(rails, ns(window[0]), ns(window[1]), no_idle, 1)
    elif window:
        found |= energy.judge(energy.window(rails, ns(window[0]), ns(window[1]), no_idle, 1), True)
    assert {key: found[key] for key in expect if key != "raises"} == {key: value for key, value in expect.items() if key != "raises"}


class Jetpack:
    """A Jetpack trace's timed phase at [ms, ms + 500] on the rails clock; its rails are never read."""

    def __init__(self, ms):
        self.ms = ms

    def timed_phases(self):
        return [{"start": ns(self.ms), "end": ns(self.ms + 500), "runs": [(0, ns(self.ms), ns(self.ms + 500))], "sleeps": []}]

    def boot_minus_monotonic(self):
        return 0

    def close(self):
        pass


def measured_two(tmp_path, rails_path, windows):
    """Each case's Jetpack trace times its window at the given ms; the rails come from rails_path."""
    from rails.trace import Trace
    benchmarks = [{"name": f"measure[{c}]", "repeatIterations": 1, "metrics": {"timeNs": {"runs": [1]}},
                   "profilerOutputs": [{"type": "PerfettoTrace", "filename": f"{c}.trace"}]} for c in windows]
    (tmp_path / "data.json").write_text(__import__("json").dumps({"benchmarks": benchmarks}))
    (tmp_path / "prepared.yaml").write_text("run: {harness: {energy: {capture: measured}}}\ncases: [" + ", ".join(f"{{id: {c}}}" for c in windows) + "]\n")
    jetpack = {f"{c}.trace": Jetpack(ms) for c, ms in windows.items()}
    for name in jetpack:
        (tmp_path / name).write_text("")
    return energy.measured_cases(tmp_path / "data.json", tmp_path / "prepared.yaml", tmp_path, [rails_path], no_idle,
                                 lambda p: jetpack.get(p.name) or Trace(p))


@pytest.mark.parametrize("trace, windows, expect", [
    ({"end_ms": 2000}, {"before": 1200, "after": 2500}, {"before": {"notMeasured": "absent"},
                                                         "after": {"notMeasured": "rails_buffer_full", "railsChunksDiscarded": 4}}),
    ({"start_ms": 1500, "end_ms": 2500}, {"early": 800, "late": 2600}, {"early": {"notMeasured": "window_uncovered"},
                                                                         "late": {"notMeasured": "rails_buffer_full"}}),
], ids=["after-a-sealed-buffer-every-later-window-is-rails-buffer-full", "a-window-before-the-first-rail-stays-uncovered-after-a-seal"])
def test_a_sealed_rails_buffer(tmp_path, trace, windows, expect):
    cases = measured_two(tmp_path, written(tmp_path, drop_ms=None, discarded=4, **trace), windows)
    assert {case: {key: cases[case].get(key, "absent") for key in want} for case, want in expect.items()} == expect


def test_only_the_rails_buffers_discarded_chunks_count(tmp_path):
    from rails.trace import Trace
    trace = Trace(written(tmp_path, drop_ms=None, end_ms=2000, discarded=0, power_buffer=1))
    try:
        assert (trace.rails_buffer(), trace.rails_loss()["railsChunksDiscarded"]) == (1, 0)
    finally:
        trace.close()
