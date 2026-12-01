import json

import pytest

from cryptobench.stages.analysis import not_measured
from cryptobench.shared.log.problems import kept_in


@pytest.mark.parametrize("prepared, measured, problems, missing", [
    ("run: {harness: {energy: {capture: measured}}}\ncases: [{id: kept}, {id: lost}, {id: dry, harness: {energy: {capture: dry}}}]\n", ["kept"],
     ["not_measured: lost"], ["lost"]),
    ("cases: [{id: a}]\n", ["a"], [], []),
], ids=["a-planned-timed-case-absent-is-one-record", "every-planned-case-measured-records-nothing"])
def test_not_measured(tmp_path, prepared, measured, problems, missing):
    (tmp_path / "prepared.yaml").write_text(prepared)
    (tmp_path / "benchmark.json").write_text(json.dumps({"cases": [{"id": i} for i in measured]}))
    with kept_in([]) as found:
        not_measured.report(tmp_path / "prepared.yaml", tmp_path / "benchmark.json")
    assert found == problems
    assert not_measured.missing(tmp_path / "prepared.yaml", tmp_path / "benchmark.json") == missing
