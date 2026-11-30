import json

import pytest

import run_counts


def process(tmp_path, name, iters, calls, gate):
    case = {"id": "a", "metrics": {"timeNs": {"iterations": calls, "runs": [1.0] * iters}}, "gate": gate}
    file = tmp_path / name
    file.write_text(json.dumps({"cases": [case, {"id": "b", "metrics": {"timeNs": {"iterations": 7, "runs": [1.0]}}}]}))
    return file


def table(tmp_path):
    run_counts.write(tmp_path / "out", [process(tmp_path, "1.json", 50, 40, {"waitedSeconds": 12.5, "discards": 2})])
    text = (tmp_path / "out/run-counts.md").read_text()
    return ("| a | 1 | 50 | 40 | 2 | 12.5 |" in text, "2 runs in all, 2 discarded for heat, 12.5 s waited for temperature" in text)


READS = [
    ("rows-come-from-every-process", lambda t: run_counts.rows([process(t, "1.json", 50, 40, {"waitedSeconds": 180.5, "discards": 1}),
                                                               process(t, "2.json", 50, 60, {"waitedSeconds": 0.0, "discards": 0})]),
     [("a", 2, "50", "40-60", 1, 180.5), ("b", 2, "1", "7", 0, 0.0)]),
    ("the-table-is-written-with-the-session-totals", table, (True, True)),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in READS])
def test_run_counts(tmp_path, read, value):
    assert read(tmp_path) == value
