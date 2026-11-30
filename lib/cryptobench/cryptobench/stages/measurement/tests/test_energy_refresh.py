"""After the end idle reading's energy again, a block record's energy lines and the run's problems hold the final verdicts, once."""
import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.stages.measurement.session import blocks

STALE, KEPT = "energy_case_invalid: a: net_not_positive", "cpu_pin_failed: b: sched_setaffinity EINVAL"
FINAL = "energy_case_flagged: a: Jetpack slept for heat after its kept runs started; they may be hot"


@pytest.fixture
def recorded(tmp_path):
    into = tmp_path / "process-1"
    into.mkdir()
    (into / "energy.json").write_text("{}")
    record = {"schemaVersion": blocks.SCHEMA, "block": 1, "processes": [{"repetition": 1, "folder": "process-1", "problems": [STALE, KEPT],
                                                                         "relaunched": [], "failed": [], "files": {}}]}
    path = paths.Measurement(tmp_path).block(1)
    path.parent.mkdir(parents=True)
    path.write_text(yaml.safe_dump(record))
    return blocks.Blocks(tmp_path, 1, 1, {}, None, lambda _entry: [], {}), into, path


@pytest.mark.parametrize("problems, redo, kept", [
    ([STALE, KEPT, FINAL], [FINAL], [KEPT, FINAL]),
    ([STALE, KEPT, STALE], [STALE], [KEPT, STALE]),
], ids=["changed-verdict", "unchanged-verdict"])
def test_the_record_and_problems_hold_the_final_lines_once(recorded, problems, redo, kept):
    pass_blocks, into, path = recorded
    blocks.refreshed(pass_blocks, {into: redo}, problems)
    [run] = yaml.safe_load(path.read_text())["processes"]
    assert run["problems"] == kept and problems == kept
    assert list(run["files"]) == ["energy.json"]
