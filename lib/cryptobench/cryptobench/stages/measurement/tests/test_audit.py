"""The campaign audit over a hand-made results root: read only, one audit.yaml."""
import json

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.errors.input_error import InputError
from cryptobench.stages.measurement.session import blocks
from cryptobench.stages.measurement.validation import audit
from testkit.files import yaml_file

RUN = {"passes": {"energy": {"samples": 3, "minWindowSeconds": 5, "betweenSamples": "none"}}}


def case_file(path, case, median):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"benchmarks": [{"name": f"measure[{case}]", "repeatIterations": 10**6, "warmupIterations": 1,
                                                "metrics": {"timeNs": {"runs": [median] * 3}}}]}))


def plan(folder):
    """The unit's preparation/prepared.yaml: cases a and b."""
    prepared = paths.RunTree(folder).preparation.prepared
    prepared.parent.mkdir(parents=True)
    prepared.write_text(yaml.safe_dump({"cases": [{"id": "a"}, {"id": "b"}]}))


def unit(root, medians, name="dev/suite", schema=blocks.SCHEMA):
    """One energy pass of len(medians) runs, cases a and b; a's medians as given; one rejected attempt and one relaunch of a."""
    folder = root / name
    (folder / "manifest.yaml").parent.mkdir(parents=True)
    (folder / "manifest.yaml").write_text("{}\n")
    plan(folder)
    pass_folder = paths.RunTree(folder).benchmark.root / "energy"
    processes = []
    for n, median in enumerate(medians, 1):
        into = pass_folder / f"process-{n}"
        case_file(into / "cases/a.json", "a", median)
        case_file(into / "cases/b.json", "b", 100.0)
        yaml_file(into / "benchmark.json", {"cases": [{"id": "a"}, {"id": "b"}]})
        (into / "order.txt").write_text("a\nb\n")
        (into / "energy-samples.yaml").write_text(yaml.safe_dump({"cases": {"b": {"samples": 3, "windowSeconds": 1.0, "shortWindow": n == 1}}}))
        processes.append({"repetition": n, "folder": into.relative_to(pass_folder).as_posix(), "problems": [], "failed": [],
                          "relaunched": [{"case": "a", "attempt": 1, "code": "miscalibrated"}] if n == 2 else [],
                          "files": blocks.run_files(into, pass_folder)})
    record = {"schemaVersion": schema, "pass": "energy", "block": 1, "runs": {"first": 1, "last": len(medians)}, "repetitions": len(medians),
              "size": len(medians), "outcome": blocks.FINISHED, "identity": {"run": RUN}, "processes": processes}
    (pass_folder / "blocks").mkdir()
    (pass_folder / "blocks/block-1.yaml").write_text(yaml.safe_dump(record))
    why = folder / "rejected/20261118T000000Z/energy/process-2/why.yaml"
    why.parent.mkdir(parents=True)
    why.write_text(yaml.safe_dump({"case": "a", "run": "energy/process-2", "attempt": 1, "findings": []}))
    return folder


def test_the_audit_counts_runs_relaunches_rejections_and_flags_an_outlier_without_changing_the_results(tmp_path):
    folder = unit(tmp_path, [100.0, 101.0, 99.0, 100.0, 400.0])
    before = sorted((p, p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file())
    written = audit.written(tmp_path)
    assert sorted((p, p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file() and p != written) == before
    document = yaml.safe_load(written.read_text())
    energy = document["units"]["dev/suite"]["energy"]
    assert energy["runs"] == 5
    assert energy["cases"]["a"] == {"runsPresent": 5, "relaunched": 1, "rejected": 1, "findings": {}, "outliers": ["energy/process-5"]}
    assert energy["cases"]["b"] == {"runsPresent": 5, "relaunched": 0, "rejected": 0, "findings": {"short_window": 1}, "outliers": []}
    assert folder.joinpath("manifest.yaml").read_text() == "{}\n"


GATED = {"gate": {"sensors": ["skin"], "kept": 36.0}, "cases": {}}
CAPPED = {"start": {"cpu7": 1800000}, "end": {}}
GAVE_UP = {"case": "a", "code": "temperature_discard_limit", "class": "temperature", "detail": "5 runs discarded (clock_capped: 5)"}


def campaign(root, listed=(), gave_up="a", repetitions=3, planned=True):
    """A single pass of repetitions runs in blocks of 1, cases a and b in each run's seeded order: run 1 kept b with a core capped, run 2 gave
    up gave_up, run 3 never measured; listed the manifest's absent: entries; planned: preparation/prepared.yaml present."""
    folder = root / "dev/suite"
    (folder / "manifest.yaml").parent.mkdir(parents=True)
    (folder / "manifest.yaml").write_text(yaml.safe_dump({"absent": list(listed)} if listed else {}))
    if planned:
        plan(folder)
    benchmark = paths.RunTree(folder).benchmark.root
    for repetition, order, files, failed, clocks in ((1, "b a", "ab", [], {"a": {"start": {}, "end": {}}, "b": CAPPED}),
                                                      (2, "a b", "ab".replace(gave_up, "") if len(gave_up) == 1 else "",
                                                       [GAVE_UP | {"case": case} for case in gave_up], {"b": {"start": {}, "end": {}}})):
        into = benchmark / f"process-{repetition}"
        (into / "cases").mkdir(parents=True)
        for case in files:
            case_file(into / f"cases/{case}.json", case, 100.0)
        yaml_file(into / "benchmark.json", {"cases": [{"id": case} for case in files]})
        (into / "order.txt").write_text("\n".join(order.split()) + "\n")
        (into / "thermal.json").write_text(json.dumps(GATED))
        (into / "clocks.yaml").write_text(yaml.safe_dump({"cases": clocks}))
        entry = {"repetition": repetition, "folder": into.relative_to(benchmark).as_posix(), "problems": [], "failed": failed, "relaunched": [],
                 "files": blocks.run_files(into, benchmark)}
        record = {"schemaVersion": blocks.SCHEMA, "pass": None, "block": repetition, "runs": {"first": repetition, "last": repetition},
                  "repetitions": repetitions, "size": 1, "outcome": blocks.FINISHED, "identity": {"run": {}}, "processes": [entry]}
        (benchmark / "blocks").mkdir(exist_ok=True)
        (benchmark / f"blocks/block-{repetition}.yaml").write_text(yaml.safe_dump(record))
    return folder


CELLS = [(2, "a", "temperature_discard_limit"), (3, "b", "never_measured"), (3, "a", "never_measured"), (1, "b", "clock_capped")]
# the manifest's absent: entries -> each cell's reruns in CELLS order
RERUNS = [
    ("no-earlier-rerun", [], [0, 0, 0, 0]),
    ("a-cell-listed-after-reruns-shows-its-count", [{"pass": None, "run": 2, "case": "a", "code": "temperature_discard_limit", "reruns": 2},
                                                   {"pass": None, "run": 1, "case": "b", "code": "clock_capped", "reruns": 1}], [2, 0, 0, 1]),
    ("an-entry-of-another-pass-is-not-this-pass-s", [{"pass": "energy", "run": 2, "case": "a", "code": "x", "reruns": 4}], [0, 0, 0, 0]),
]


@pytest.mark.parametrize("listed, reruns", [row[1:] for row in RERUNS], ids=[row[0] for row in RERUNS])
def test_the_audit_lists_every_absent_cell_missing_first_and_the_runs_each_case_needs(tmp_path, capsys, listed, reruns):
    campaign(tmp_path, listed)
    before = sorted((p, p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file())
    single = audit.audit(tmp_path)["units"]["dev/suite"]["single"]
    assert sorted((p, p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()) == before
    assert single["absent"] == [{"run": run, "case": case, "code": code, "reruns": n} for (run, case, code), n in zip(CELLS, reruns)]
    assert single["needed"] == {"a": 2, "b": 2}
    out = capsys.readouterr().out.splitlines()
    again = lambda n: f", still absent after {n} rerun{'s' if n != 1 else ''}" if n else ""
    assert [line for line in out if line.startswith(("absent:", "needed:"))] == [
        f"absent:    dev/suite single: run {run}: {case} ({code}{again(n)})" for (run, case, code), n in zip(CELLS, reruns)] + [
        "needed:    dev/suite single: 4 runs: a 2, b 2"]


DISCARDED, CAPPED_B = "temperature_discard_limit", (1, "b", "clock_capped")
# the campaign's shape -> its absent cells (run, case, code) in the order a rerun fills them, or the refusal
ORDER_ROWS = [
    ("each-run-lists-its-cells-in-its-own-order-txt", {"gave_up": "ab", "repetitions": 2}, [(2, "a", DISCARDED), (2, "b", DISCARDED), CAPPED_B]),
    ("a-missing-plan-unverifies-every-run-each-listed-in-its-own-order", {"repetitions": 2, "planned": False},
     [(1, "b", "block_unverified"), (1, "a", "block_unverified"), (2, "a", "block_unverified"), (2, "b", "block_unverified")]),
    ("a-missing-plan-with-a-run-without-order-txt-is-refused-never-empty", {"planned": False},
     r"^missing_file: .*prepared\.yaml; run 3 has no order\.txt"),
]


@pytest.mark.parametrize("shape, cells", [row[1:] for row in ORDER_ROWS], ids=[row[0] for row in ORDER_ROWS])
def test_absent_cells_follow_each_run_s_order_and_a_missing_plan_never_reads_as_nothing_absent(tmp_path, shape, cells):
    campaign(tmp_path, **shape)
    if isinstance(cells, str):
        with pytest.raises(InputError, match=cells):
            audit.audit(tmp_path)
        return
    assert [(cell["run"], cell["case"], cell["code"]) for cell in audit.audit(tmp_path)["units"]["dev/suite"]["single"]["absent"]] == cells


def test_superseded_units_are_not_audited_and_few_runs_flag_nothing(tmp_path):
    unit(tmp_path, [100.0, 400.0])
    (tmp_path / "dev/suite/superseded/x").mkdir(parents=True)
    (tmp_path / "dev/suite/superseded/x/manifest.yaml").write_text("{}\n")
    document = audit.audit(tmp_path)
    assert list(document["units"]) == ["dev/suite"] and document["units"]["dev/suite"]["energy"]["cases"]["a"]["outliers"] == []


def test_a_unit_of_an_older_record_schema_is_refused_by_its_line_and_the_others_are_audited(tmp_path, capsys):
    unit(tmp_path, [100.0, 101.0], "old/suite", schema=blocks.SCHEMA - 1)
    unit(tmp_path, [100.0, 101.0], "new/suite")
    with pytest.raises(InputError, match=r"^unsupported_schema_version: 1 of 2 units refused, the others audited in ") as stopped:
        audit.written(tmp_path)
    assert exit_of(stopped.value.code) == 65
    document = yaml.safe_load((tmp_path / paths.AUDIT).read_text())
    assert document["units"]["new/suite"]["energy"]["runs"] == 2
    refused = document["units"]["old/suite"]["refused"]
    assert refused.startswith("unsupported_schema_version: ") and refused.endswith(f": {blocks.SCHEMA - 1}, this build reads {blocks.SCHEMA}; audit it from its freeze")
    assert refused in capsys.readouterr().out
