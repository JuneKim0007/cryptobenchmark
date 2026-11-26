"""A rails trace with a dropped packet, built with perfetto's protos and read by trace_processor: skipped packets, recovery at a clear, rails_gap."""
import pytest

import energy  # noqa: E402

pb = pytest.importorskip("perfetto.protos.perfetto.trace.perfetto_trace_pb2")
CLEARED, NEEDS = 1, 2
RAILS = ("RAIL_A", "RAIL_B")


def no_idle(_start, _end):
    return 0.0


def written(folder, drop_ms, clear_ms=None, end_ms=4000, discarded=0):
    """Rail packets every 100 ms on one sequence, as android.power writes them; after the drop only a clear brings the descriptors back."""
    trace = pb.Trace()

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
    for ms in range(1000, end_ms, 100):
        packet(ms, CLEARED | NEEDS if ms in (1000, clear_ms) else NEEDS, dropped=ms == drop_ms)
    if discarded:
        stats = trace.packet.add()
        stats.trusted_packet_sequence_id, stats.timestamp = 1, end_ms * 1_000_000
        stats.trace_stats.buffer_stats.add().chunks_discarded = discarded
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


def test_without_a_clear_every_rail_packet_after_the_drop_is_skipped_and_the_window_after_it_is_uncovered(tmp_path):
    rails, skipped = read(written(tmp_path, drop_ms=2000))
    assert skipped == 20 and max(t for t, _ in rails.summed["RAIL_A"]) == ns(1900)
    with pytest.raises(energy.NotMeasured, match="window_uncovered"):
        energy.window(rails, ns(2500), ns(3500), no_idle, 1)


def test_a_clear_brings_the_rails_back_on_the_same_tracks(tmp_path):
    rails, skipped = read(written(tmp_path, drop_ms=2000, clear_ms=2500))
    assert skipped == 5 and sorted(rails.summed) == list(RAILS)
    assert [t for t, _ in rails.summed["RAIL_A"]][9:11] == [ns(1900), ns(2500)]


def test_a_window_edge_inside_the_lost_polls_is_rails_gap(tmp_path):
    rails, _ = read(written(tmp_path, drop_ms=2000, clear_ms=2500))
    result = energy.judge(energy.window(rails, ns(2200), ns(3500), no_idle, 1), True)
    assert result["railsGap"] and "rails_gap" in result["invalid"]


def test_a_gap_inside_the_window_under_a_second_keeps_the_joules_and_the_case_valid(tmp_path):
    rails, _ = read(written(tmp_path, drop_ms=2000, clear_ms=2500))
    result = energy.judge(energy.window(rails, ns(1000), ns(3900), no_idle, 1), True)
    assert result["valid"] and result["widestGapSeconds"] == pytest.approx(0.6)
    assert result["joules"] == pytest.approx((2900 + 5800) / 1e6)


def test_a_gap_inside_the_window_over_a_second_is_rails_gap(tmp_path):
    rails, _ = read(written(tmp_path, drop_ms=2000, clear_ms=3200, end_ms=5500))
    result = energy.judge(energy.window(rails, ns(1500), ns(4800), no_idle, 1), True)
    assert result["invalid"] == ["rails_gap"] and result["widestGapSeconds"] == pytest.approx(1.3)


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


def test_after_a_sealed_rails_buffer_every_later_window_is_rails_buffer_full_not_window_uncovered(tmp_path):
    from rails.trace import Trace
    path = written(tmp_path, drop_ms=None, end_ms=2000, discarded=4)
    benchmarks = [{"name": f"measure[{c}]", "repeatIterations": 1, "metrics": {"timeNs": {"runs": [1]}},
                   "profilerOutputs": [{"type": "PerfettoTrace", "filename": f"{c}.trace"}]} for c in ("before", "after")]
    (tmp_path / "data.json").write_text(__import__("json").dumps({"benchmarks": benchmarks}))
    (tmp_path / "prepared.yaml").write_text("run: {harness: {energy: {capture: measured}}}\ncases: [{id: before}, {id: after}]\n")
    jetpack = {"before.trace": Jetpack(1200), "after.trace": Jetpack(2500)}
    for name in jetpack:
        (tmp_path / name).write_text("")
    cases = energy.measured_cases(tmp_path / "data.json", tmp_path / "prepared.yaml", tmp_path, path, no_idle,
                                  lambda p: jetpack.get(p.name) or Trace(p))
    assert cases["after"]["notMeasured"] == "rails_buffer_full" and cases["after"]["railsChunksDiscarded"] == 4
    assert "notMeasured" not in cases["before"]
