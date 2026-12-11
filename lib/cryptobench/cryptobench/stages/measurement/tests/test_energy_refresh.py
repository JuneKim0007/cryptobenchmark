"""A run's energy lines after its energy.json is written again, by a case measured again or the end idle reading's energy again: the lines of
the cases judged anew are regenerated from the file before and after, a kept case's lines stay, and the run's problems hold each once."""
import json
import types

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.log.problems import kept_in
from cryptobench.stages.measurement.energy import verdicts
from cryptobench.stages.measurement.session import blocks

INVALID_A, HOT_A = {"valid": False, "invalid": ["net_not_positive"]}, {"valid": True, "heatSleepAfterKeptRuns": True}
VALID, HOT_B = {"valid": True}, {"valid": True, "heatSleepAfterKeptRuns": True}
STALE, KEPT = "energy_case_invalid: a: net_not_positive", "cpu_pin_failed: b: sched_setaffinity EINVAL"
FINAL = "energy_case_flagged: a: Jetpack slept for heat after its kept runs started; they may be hot"
FLAGGED_B = "energy_case_flagged: b: Jetpack slept for heat after its kept runs started; they may be hot"
CRASH = {"case": "a", "code": "crash", "class": "crash", "detail": "INSTRUMENTATION_RESULT: shortMsg=Process crashed."}
CRASHED = "case_failed: a: crash: INSTRUMENTATION_RESULT: shortMsg=Process crashed."
BEFORE = {"a": INVALID_A, "b": HOT_B}


def energy(into, cases):
    paths.Measurement(into).energy.write_text(json.dumps({"cases": cases}))


@pytest.fixture
def folder(tmp_path):
    into = tmp_path / "process-1"
    into.mkdir()
    energy(into, BEFORE)
    return tmp_path, into


def refresh(root, into, run, problems, judged, report):
    """The end reading's energy again after the run's record."""
    report()
    path = paths.Measurement(root).block(1)
    path.parent.mkdir(parents=True)
    path.write_text(yaml.safe_dump({"schemaVersion": blocks.SCHEMA, "block": 1, "processes": [run]}))
    blocks.refreshed(blocks.Blocks(root, 1, 1, {}, None, lambda _entry: ["checked"], {}), {into: judged}, problems)
    return yaml.safe_load(path.read_text())["processes"][0]


def remeasure(root, into, run, problems, judged, report):
    """Case a measured again in the run's folder."""
    redo = lambda _repetition, _cases, _failed: report() or types.SimpleNamespace(relaunched=[], failed=[], judged=judged)
    blocks.Measured(blocks.Blocks(root, 1, 1, {}, None, lambda _entry: ["checked"], {}), lambda _repetition: into, redo, problems).remeasured(run, {"a": []})
    return run


# (how energy.json is written again, the run's failed entries, the cases judged anew, energy.json after) -> the run's lines, in its entry and problems
ROWS = [
    ("refresh-a-re-measured-case-s-old-line-is-replaced", refresh, [], {"a", "b"}, {"a": HOT_A, "b": VALID}, [KEPT, FINAL]),
    ("refresh-an-unchanged-verdict-stays-once", refresh, [], {"a", "b"}, {"a": INVALID_A, "b": VALID}, [KEPT, STALE]),
    ("refresh-a-kept-case-keeps-its-flag-line", refresh, [], {"a"}, {"a": HOT_A, "b": HOT_B}, [KEPT, FLAGGED_B, FINAL]),
    ("redo-a-re-measured-case-s-old-line-is-replaced", remeasure, [], {"a"}, {"a": HOT_A, "b": HOT_B}, [KEPT, FLAGGED_B, FINAL]),
    ("redo-a-kept-case-s-flag-line-survives-the-redo-of-another", remeasure, [], {"a"}, {"a": VALID, "b": HOT_B}, [KEPT, FLAGGED_B]),
    ("redo-a-case-judged-again-unlaunched-is-not-doubled", remeasure, [], {"a", "b"}, {"a": VALID, "b": HOT_B}, [KEPT, FLAGGED_B]),
    ("redo-its-failed-line-leaves-with-it", remeasure, [CRASH], {"a"}, {"a": VALID, "b": HOT_B}, [KEPT, FLAGGED_B]),
]


@pytest.mark.parametrize("how, failed, judged, after, expect", [row[1:] for row in ROWS], ids=[row[0] for row in ROWS])
def test_energy_written_again_swaps_exactly_the_lines_of_the_cases_judged_anew(folder, how, failed, judged, after, expect):
    root, into = folder
    lines = [CRASHED] * bool(failed) + [STALE, KEPT, FLAGGED_B]
    problems = list(lines)
    energy(into, after)

    def report():
        with kept_in(problems):
            verdicts.reported({case: after[case] for case in judged})
    run = how(root, into, {"repetition": 1, "folder": "process-1", "problems": lines, "relaunched": [], "failed": failed, "files": {}}, problems,
              {case: BEFORE[case] for case in judged}, report)
    assert run["problems"] == expect and problems == expect
    assert list(run["files"]) == ["energy.json"] and run["findings"] == ["checked"]
