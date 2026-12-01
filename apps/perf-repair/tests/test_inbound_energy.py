"""data_handler/inbound/energy.py and device/energy.py: the invalid cases of every energy.json a manifest lists, and the findings they make."""
import json

import pytest

from perfrepair.data_handler.inbound.energy import invalid_cases
from perfrepair.device.energy import report_invalid
from testkit.capture import log_records


def tree(tmp_path, energy, manifest):
    """energy: relative path -> its cases (a str is written as is); manifest: manifest.yaml's text."""
    for name, cases in energy.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(cases if isinstance(cases, str) else json.dumps({"cases": cases}))
    (tmp_path / "manifest.yaml").write_text(manifest)
    return tmp_path / "manifest.yaml"


SHORT = {"valid": False, "invalid": ["short_window"]}

# id, the energy files, manifest.yaml, the invalid cases (case, reasons, the file's folder)
INVALID = [
    ("each-listed-file-gives-its-invalid-cases-and-a-missing-one-none",
     {"p1/energy.json": {"c1": {"valid": True, "invalid": []}, "c2": {"valid": False, "invalid": ["short_window", "window_uncovered"]}},
      "p2/energy.json": {"c3": SHORT}},
     "files:\n  energy: [p1/energy.json, p2/energy.json, p3/energy.json]\n",
     [("c2", ("short_window", "window_uncovered"), "p1"), ("c3", ("short_window",), "p2")]),
    ("a-manifest-without-energy-has-no-case", {}, "schemaVersion: 1\nmode: device\n", []),
]


@pytest.mark.parametrize("energy, manifest, cases", [pytest.param(*row[1:], id=row[0]) for row in INVALID])
def test_invalid_cases(tmp_path, energy, manifest, cases):
    assert [(c.case, c.reasons, c.file.parent.name) for c in invalid_cases(tree(tmp_path, energy, manifest))] == cases


# id, the energy files, manifest.yaml, what report_invalid returns, its findings (item, outcome, code, detail, processes; {tmp}: the folder)
FINDINGS = [
    ("a-case-invalid-in-several-processes-is-one-finding", {"p1/energy.json": {"c": SHORT}, "p2/energy.json": {"c": SHORT}},
     "files:\n  energy: [p1/energy.json, p2/energy.json]\n", 1, [("c", "warn", "energy_invalid", "short_window", 2)]),
    ("an-unreadable-energy-file-is-a-finding-and-no-failure", {"energy.json": "{not json"}, "files:\n  energy: energy.json\n", 0,
     [("{tmp}/manifest.yaml", "warn", "energy_unreadable",
       "InputError: invalid_json: {tmp}/energy.json: Expecting property name enclosed in double quotes at line 1 column 2", None)]),
]


@pytest.mark.parametrize("energy, manifest, invalid, findings", [pytest.param(*row[1:], id=row[0]) for row in FINDINGS])
def test_findings(tmp_path, energy, manifest, invalid, findings):
    with log_records("events") as events:
        assert report_invalid(tree(tmp_path, energy, manifest)) == invalid
    fill = lambda v: v.replace("{tmp}", str(tmp_path)) if isinstance(v, str) else v  # noqa: E731
    assert [(e.item, e.outcome, e.data["code"], e.detail, e.data.get("processes")) for e in events if e.event == "finding"] == [
        tuple(fill(v) for v in f) for f in findings]
