"""energyJ's kind from benchmark.json to the message: inbound keeps it, the render labels it (the dossier's estimates: test_dossier.py)."""
import json
from dataclasses import replace

import pytest
from helpers import summary
from testkit.flows.perf_repair.names import ANY_EVIDENCE
from select_data import item
from dossier_data import ROWS, build, scope

from perfrepair.data_handler.inbound.results import read_results
from perfrepair.ai.select.render import render
from perfrepair.dto.measurement import Measurements
from perfrepair.dto.dossier import Dossier
from perfrepair.validation.measurements import validate_measurements


def benchmark(tmp_path, block):
    path = tmp_path / "benchmark.json"
    metrics = {"timeNs": {"iterations": 1, "runs": [10.0, 11.0]}} | ({"energyJ": block} if block else {})
    path.write_text(json.dumps({"cases": [{"id": "c", "type": "T", "algorithm": "A", "provider": "P", "operation": "OP",
                                           "parameters": {}, "metrics": metrics}]}))
    return path


def test_inbound_carries_the_kind_on_the_energy_metric_only(tmp_path):
    rows, m, _ = read_results(benchmark(tmp_path, {"iterations": 9, "runs": [0.5], "source": "manafa", "kind": "estimated"}))
    assert m["c"]["energyJ"].kind == "estimated" and m["c"]["energyJ"].median == 0.5 and m["c"]["timeNs"].kind is None
    document = Measurements({}, [], m)
    assert document.to_json()["measurements"]["c"]["energyJ"]["kind"] == "estimated"
    assert "kind" not in document.to_json()["measurements"]["c"]["timeNs"]
    assert Measurements.from_json(document.to_json()).byRow["c"]["energyJ"].kind == "estimated"
    assert validate_measurements(document, rows) == []


def test_a_file_without_a_kind_reads_as_rails_and_one_without_energy_has_no_key(tmp_path):
    assert read_results(benchmark(tmp_path, {"iterations": 9, "runs": [0.5]}))[1]["c"]["energyJ"].kind == "measured"
    assert "energyJ" not in read_results(benchmark(tmp_path, None))[1]["c"]


PAIR = [r for r in ROWS if r.rowId in ("c64", "o64")]
ESTIMATED = {"c64": {"timeNs": summary(100), "energyJ": replace(summary(10), kind="estimated")},
             "o64": {"timeNs": summary(80), "energyJ": replace(summary(5), kind="estimated")}}
ZERO = {"c64": {"timeNs": summary(100), "allocationCount": summary(0, spread=0)}, "o64": {"timeNs": summary(80), "allocationCount": summary(3)}}


# id, the measurements, a line the rendered message holds (the dossier's estimates themselves: test_dossier.py)
RENDERED = [
    ("two-estimated-sides-are-labelled", ESTIMATED, "energyJ@64 (estimated) 0.500"),
    ("a-zero-median-current-says-why-it-has-no-estimate", ZERO, "no estimate: allocationCount at OP1 key 128 input 64 WARM: zero_median"),
]


@pytest.mark.parametrize("measurements, line", [pytest.param(*row[1:], id=row[0]) for row in RENDERED])
def test_rendered(tmp_path, measurements, line):
    document = build([scope()], tmp_path, rows=PAIR, measurements=measurements, perf=ANY_EVIDENCE)
    assert line in render(item(Dossier.from_json(document["dossiers"][0])))
