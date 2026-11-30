"""After the end idle reading's energy again, a block record's energy lines and the run's problems hold the final verdicts, once."""
import yaml

from cryptobench.shared import paths
from cryptobench.stages.measurement.session import blocks

STALE, KEPT = "energy_case_invalid: a: net_not_positive", "cpu_pin_failed: b: sched_setaffinity EINVAL"


def recorded_block(tmp_path):
    into = tmp_path / "process-1"
    into.mkdir()
    (into / "energy.json").write_text("{}")
    record = {"schemaVersion": blocks.SCHEMA, "block": 1, "processes": [{"repetition": 1, "folder": "process-1", "problems": [STALE, KEPT],
                                                                         "relaunched": [], "failed": [], "files": {}}]}
    path = paths.Measurement(tmp_path).block(1)
    path.parent.mkdir(parents=True)
    path.write_text(yaml.safe_dump(record))
    return blocks.Blocks(tmp_path, 1, 1, {}, None, lambda _entry: [], {}), into, path


def test_a_changed_verdict_replaces_the_stale_line_in_the_record_and_in_problems(tmp_path):
    pass_blocks, into, path = recorded_block(tmp_path)
    final = "energy_case_flagged: a: Jetpack slept for heat after its kept runs started; they may be hot"
    problems = [STALE, KEPT, final]
    blocks.refreshed(pass_blocks, {into: [final]}, problems)
    [run] = yaml.safe_load(path.read_text())["processes"]
    assert run["problems"] == [KEPT, final] and problems == [KEPT, final]
    assert run["files"] == {"energy.json": blocks.run_files(into, tmp_path)["energy.json"]}


def test_an_unchanged_verdict_stays_once(tmp_path):
    pass_blocks, into, path = recorded_block(tmp_path)
    problems = [STALE, KEPT, STALE]
    blocks.refreshed(pass_blocks, {into: [STALE]}, problems)
    assert yaml.safe_load(path.read_text())["processes"][0]["problems"] == [KEPT, STALE] and problems == [KEPT, STALE]
