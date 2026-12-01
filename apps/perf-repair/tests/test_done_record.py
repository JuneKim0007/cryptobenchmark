"""RunRecord: the run id, onExisting, the done marks it owns, and that no other module writes them."""
import re
from pathlib import Path

import pytest

from cryptobench.shared.paths import AppTree, RunTree
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.document.document import read_json
from perfrepair.run_dir.done_record import (
    DONE,
    FAILED,
    OVERWRITE,
    RESUME,
    RUNNING,
    SKIP,
    STOPPED,
    RunRecord,
)

INPUTS = {"tree": "t", "device": False}


def device(tmp_path, apps=("a",)):
    folder = tmp_path / "dev"
    for app in apps:
        (folder / app).mkdir(parents=True)
        (folder / app / "app.json").write_text("{}")
    (RunTree(folder).device).write_text("schemaVersion: 1\n")
    return folder


def done(folder, run_id=None, **kw):
    r = RunRecord.open(folder, run_id, **kw)
    r.app_step("a", "app")
    r.app_done("a", INPUTS, "ok")
    r.close()
    return r


def test_an_empty_id_is_a_new_timestamp_never_an_existing_run(tmp_path):
    folder = device(tmp_path)
    first, second = done(folder), done(folder)
    assert re.fullmatch(r"\d{8}T\d{6}Z(-\d+)?", first.id) and first.id != second.id
    # a generated id never overwrites: the first run's done mark stays
    assert RunRecord.open(folder).is_done("a", INPUTS)


# id, onExisting (None: not given) for a run id that has a record -> (done, device record kept, the record's apps), or the refusal
@pytest.mark.parametrize("on_existing, outcome", [
    pytest.param(None, (False, False, {}), id="the-default-overwrites"),
    pytest.param(OVERWRITE, (False, False, {}), id="overwrite-clears-every-done-mark-and-the-device-record"),
    pytest.param(RESUME, (True, True, {"a": {"status": DONE, "step": "app", "outcome": "ok"}}), id="resume-keeps-them"),
    pytest.param(SKIP, "run_exists: run r1 has a record ({tmp}/dev/runs/run_r1.json); onExisting skip runs nothing",
                 id="skip-runs-nothing"),
])
def test_on_existing(tmp_path, on_existing, outcome):
    folder = device(tmp_path)
    done(folder, "r1")
    try:
        r = RunRecord.open(folder, "r1", **({} if on_existing is None else {"on_existing": on_existing}))
    except InputError as e:
        assert str(e).replace(str(tmp_path), "{tmp}") == outcome
        return
    r.close()
    assert (r.is_done("a", INPUTS), RunTree(folder).device.exists(), read_json(RunTree(folder).runs / "run_r1.json")["apps"]) == outcome


def test_each_step_and_outcome_is_on_disk_at_once(tmp_path):
    folder = device(tmp_path)
    r = RunRecord.open(folder, "r1")
    on_disk = lambda: read_json(r.path)
    assert on_disk()["device"] == {"status": RUNNING}
    r.device_done()
    r.app_step("a", "dossier")
    assert on_disk()["device"] == {"status": DONE} and on_disk()["apps"]["a"] == {"status": RUNNING, "step": "dossier"}
    r.app_failed("a", "replace", "replace_failed: x")
    assert on_disk()["apps"]["a"] == {"status": FAILED, "step": "replace", "reason": "replace_failed: x"}
    r.device_done(STOPPED, "grouping", "interrupted")
    assert on_disk()["device"] == {"status": STOPPED, "step": "grouping", "reason": "interrupted"}


def test_the_first_step_of_a_rerun_clears_the_done_mark_and_the_report(tmp_path):
    folder = device(tmp_path)
    done(folder)
    paths = AppTree(folder, "a")
    paths.report.write_text("{}")
    r = RunRecord.open(folder)
    r.app_step("a", "app")
    assert not paths.finished.exists() and not paths.report.exists()
    paths.report.write_text("{}")
    r.app_step("a", "dossier")
    assert paths.report.exists()


# schemaVersion true is a bool, never the number 1, as DocumentKind reads it
@pytest.mark.parametrize("content", ["", '{"tree": ', "[]", "null", '{"tree": "t", "device": false}',
                                     '{"schemaVersion": true, "inputs": {"tree": "t", "device": false}}'])
def test_an_unreadable_or_old_done_mark_is_not_done(tmp_path, content):
    folder = device(tmp_path)
    AppTree(folder, "a").finished.write_text(content)
    assert not RunRecord.open(folder).is_done("a", INPUTS)


def test_only_the_record_writes_the_run_record_and_the_done_marks():
    src = Path(__file__).parents[1] / "src" / "perfrepair"
    for pattern in (r"\.finished\b", r"\.run_record\(", r"\.device\.unlink|\.device, dump_yaml"):
        assert [str(p.relative_to(src)) for p in src.rglob("*.py") if re.search(pattern, p.read_text())] == ["run_dir/done_record.py"]


def test_the_settings_tree_is_stored_and_a_resume_without_one_keeps_it(tmp_path):
    record = RunRecord.open(tmp_path, "one", settings={"tree": [{"key": "settings"}]})
    record.close()
    assert read_json(record.path)["settings"] == {"tree": [{"key": "settings"}]}
    record = RunRecord.open(tmp_path, "one", RESUME)
    record.close()
    assert read_json(record.path)["settings"] == {"tree": [{"key": "settings"}]}
