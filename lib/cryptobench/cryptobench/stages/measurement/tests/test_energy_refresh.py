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


# (the entries the redo judged anew, its energy.json after) -> the record's problems and the run's
REFRESHED = [
    ("a-re-measured-case-s-old-line-is-replaced", {"a", "b"}, {"a": HOT_A, "b": VALID}, [KEPT, FINAL], [KEPT, FINAL]),
    ("an-unchanged-verdict-stays-once", {"a", "b"}, {"a": INVALID_A, "b": VALID}, [KEPT, STALE], [KEPT, STALE]),
    ("a-kept-case-keeps-its-flag-line", {"a"}, {"a": HOT_A, "b": HOT_B}, [KEPT, FLAGGED_B, FINAL], [KEPT, FLAGGED_B, FINAL]),
]


@pytest.mark.parametrize("judged, after, record, left", [row[1:] for row in REFRESHED], ids=[row[0] for row in REFRESHED])
def test_the_end_reading_s_record_and_problems_hold_the_final_lines_once(folder, judged, after, record, left):
    root, into = folder
    path = paths.Measurement(root).block(1)
    path.parent.mkdir(parents=True)
    path.write_text(yaml.safe_dump({"schemaVersion": blocks.SCHEMA, "block": 1, "processes": [
        {"repetition": 1, "folder": "process-1", "problems": [STALE, KEPT, FLAGGED_B], "relaunched": [], "failed": [], "files": {}}]}))
    energy(into, after)
    problems = [STALE, KEPT, FLAGGED_B] + verdicts.case_lines({case: after[case] for case in judged})
    blocks.refreshed(blocks.Blocks(root, 1, 1, {}, None, lambda _entry: ["checked"], {}), {into: {case: BEFORE[case] for case in judged}}, problems)
    [run] = yaml.safe_load(path.read_text())["processes"]
    assert run["problems"] == record and problems == left
    assert list(run["files"]) == ["energy.json"] and run["findings"] == ["checked"]


# (the run's failed entries, the cases the redo's energy judged anew, its energy.json after) -> the run entry's problems and the run's
REMEASURED = [
    ("a-re-measured-case-s-old-line-is-replaced", [], {"a"}, {"a": HOT_A, "b": HOT_B}, [KEPT, FLAGGED_B, FINAL]),
    ("a-kept-case-s-flag-line-survives-the-redo-of-another", [], {"a"}, {"a": VALID, "b": HOT_B}, [KEPT, FLAGGED_B]),
    ("a-case-judged-again-unlaunched-is-not-doubled", [], {"a", "b"}, {"a": VALID, "b": HOT_B}, [KEPT, FLAGGED_B]),
    ("its-failed-line-leaves-with-it", [CRASH], {"a"}, {"a": VALID, "b": HOT_B}, [KEPT, FLAGGED_B]),
]


@pytest.mark.parametrize("failed, judged, after, expect", [row[1:] for row in REMEASURED], ids=[row[0] for row in REMEASURED])
def test_a_case_measured_again_replaces_exactly_its_lines(folder, failed, judged, after, expect):
    root, into = folder
    lines = [CRASHED] * bool(failed) + [STALE, KEPT, FLAGGED_B]
    problems = list(lines)

    def redo(_repetition, _cases, _failed):
        energy(into, after)
        with kept_in(problems):
            verdicts.reported({case: after[case] for case in judged})
        return types.SimpleNamespace(relaunched=[], failed=[], judged={case: BEFORE[case] for case in judged})
    run = {"repetition": 1, "folder": "process-1", "relaunched": [], "failed": failed}
    measured = blocks.Measured(blocks.Blocks(root, 1, 1, {}, None, lambda _entry: [], {}), lambda _repetition: into, redo, problems)
    measured.remeasured(run, {"a": []}, lines)
    assert run["problems"] == expect and problems == expect
