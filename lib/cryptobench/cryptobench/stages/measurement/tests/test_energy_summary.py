"""energy_summary: one line per process from its energy.json: cases, valid, the invalid reasons by count, the window spread."""
import json

from cryptobench.stages.measurement.session import energy_hook


def test_the_summary_counts_reasons_and_spreads_windows(tmp_path, capsys):
    cases = {"a": {"valid": True, "windowSeconds": 5.0}, "b": {"valid": False, "invalid": ["short_window"], "windowSeconds": 2.0},
             "c": {"valid": False, "invalid": ["short_window", "rails_gap"], "windowSeconds": 8.0}}
    (tmp_path / "energy.json").write_text(json.dumps({"cases": cases}))
    energy_hook.summarized(2, tmp_path / "energy.json")
    assert capsys.readouterr().out == ("energy_summary: process 2: 3 cases, 1 valid; invalid: short_window: 2, rails_gap: 1; "
                                       "window min/median/max 2.00/5.00/8.00 s\n")


def test_no_energy_json_says_nothing(tmp_path, capsys):
    energy_hook.summarized(1, tmp_path / "energy.json")
    assert capsys.readouterr().out == ""
