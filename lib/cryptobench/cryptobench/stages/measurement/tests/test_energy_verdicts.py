"""The lines the host writes from energy.json's entries: each invalid case, then the heat and excluded-rails flags, then the rails lost per
capture; the run's problems hold each."""
import pytest

from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement.energy import verdicts

HOT = "Jetpack slept for heat after its kept runs started; they may be hot"
# energy.json's entries -> the lines in the order written
REPORTED = [
    ("invalid-then-heat-then-excluded",
     {"x": {"valid": True, "excludedHigh": True, "excludedShare": 0.123}, "h": {"valid": True, "heatSleepAfterKeptRuns": True},
      "i": {"valid": False, "invalid": ["short_window", "rails_gap"]}},
     ["energy_case_invalid: i: short_window, rails_gap", f"energy_case_flagged: h: {HOT}",
      "energy_case_flagged: x: excluded rails 12% of the summed load; the supply side carried load"]),
    ("manafa-s-not-measured-reason", {"m1": {"valid": False, "invalid": ["not_measured: window_uncovered"]}, "d1": {"valid": True}},
     ["energy_case_invalid: m1: not_measured: window_uncovered"]),
    ("one-loss-line-per-capture-its-largest",
     {"m1": {"capture": "measured", "railsPacketsSkipped": 5, "valid": True}, "m2": {"capture": "measured", "railsPacketsSkipped": 3, "valid": True},
      "d1": {"capture": "dry", "railsPacketsSkipped": 0, "railsChunksDiscarded": 2, "valid": True}},
     ["rails_packets_skipped: measured: the trace reader skipped 5 rail packets after a dropped packet; a window across the loss is rails_gap",
      "rails_buffer_full: dry: the rails buffer discarded 2 chunks and took no more rails; every window after that is rails_buffer_full"]),
    ("an-entry-without-a-verdict-says-nothing", {"a": {"by": 1}}, []),
]


@pytest.mark.parametrize("entries, expect", [row[1:] for row in REPORTED], ids=[row[0] for row in REPORTED])
def test_each_entry_s_lines_in_the_order_written(entries, expect):
    assert verdicts.case_lines(entries) + verdicts.loss_lines(entries) == expect
    with kept_in([]) as problems:
        verdicts.reported(entries)
    assert problems == expect
