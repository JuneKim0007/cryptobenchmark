"""energy_summary: one line per process from its energy.json: cases, valid, the invalid reasons by count, the window spread."""
import json

import pytest

from cryptobench.stages.measurement.session import energy_hook

MIXED = {"a": {"valid": True, "windowSeconds": 5.0}, "b": {"valid": False, "invalid": ["short_window"], "windowSeconds": 2.0},
         "c": {"valid": False, "invalid": ["short_window", "rails_gap"], "windowSeconds": 8.0}}


@pytest.mark.parametrize("cases, line", [
    (MIXED, "energy_summary: process 2: 3 cases, 1 valid; invalid: short_window: 2, rails_gap: 1; window min/median/max 2.00/5.00/8.00 s\n"),
    ({"a": {"valid": True, "windowSeconds": None}}, "energy_summary: process 2: 1 cases, 1 valid\n"),
    (None, ""),
    ("{damaged", "notice: energy_failed: invalid_json: "),
], ids=["mixed", "no-window", "no-energy-json", "damaged-is-the-guarded-energy-failure"])
def test_the_summary_of_a_process(tmp_path, capsys, cases, line):
    if cases is not None:
        (tmp_path / "energy.json").write_text(cases if isinstance(cases, str) else json.dumps({"cases": cases}))
    energy_hook.energy_stage.guarded(lambda: energy_hook.summarized(2, tmp_path / "energy.json"))
    printed = capsys.readouterr()
    assert (printed.out + printed.err).startswith(line) and (line or not printed.out + printed.err)
