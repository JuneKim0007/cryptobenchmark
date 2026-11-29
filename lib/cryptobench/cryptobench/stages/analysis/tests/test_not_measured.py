import json

from cryptobench.stages.analysis import not_measured
from cryptobench.shared.log.problems import kept_in


def test_a_planned_timed_case_absent_from_the_results_is_one_record(tmp_path):
    prepared, benchmark = tmp_path / "prepared.yaml", tmp_path / "benchmark.json"
    prepared.write_text("run: {harness: {energy: {capture: measured}}}\n"
                        "cases: [{id: kept}, {id: lost}, {id: dry, harness: {energy: {capture: dry}}}]\n")
    benchmark.write_text(json.dumps({"cases": [{"id": "kept"}]}))
    with kept_in([]) as problems:
        not_measured.report(prepared, benchmark)
    assert problems == ["not_measured: lost"]


def test_a_run_that_measured_every_planned_case_records_nothing(tmp_path):
    prepared, benchmark = tmp_path / "prepared.yaml", tmp_path / "benchmark.json"
    prepared.write_text("cases: [{id: a}]\n")
    benchmark.write_text(json.dumps({"cases": [{"id": "a"}]}))
    assert not_measured.missing(prepared, benchmark) == []
