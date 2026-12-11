"""Resuming a stopped run by blocks of run.resumeBlockRuns, through pipeline.main on the fake phone: the probe and configure are faked; publish,
measure, the block records and the manifest are real."""
import json
import pathlib
import types

import pytest
import yaml

import test_rerun_safety
from cryptobench.shared import paths
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.results import absent_entries, identity, run_record
from cryptobench.stages.verification import check
from perfrepair.config.device_results import fill_device_results, select_device
from cryptobench.stages.measurement.session import blocks
from cryptobench.stages.measurement.session import variant_order
from testkit.fakes.device import OK, PROBE, Energy, Phone
from test_device_benchmark_flow import MEASURED
from test_rerun_safety import Rerun, manifest_of, written


def stopped(rerun, run, **at):
    """A KeyboardInterrupt at the at["launch"]-th case launch or at["boot"]-th boot id read of this run, once; returns the phone, whose
    launches then count the next run's case launches."""
    phone = rerun.phone
    phone.stop_at, phone.launches, phone.boots = dict(at), 0, 0
    with pytest.raises(KeyboardInterrupt):
        rerun(run)
    phone.stop_off()
    return phone


def counting(phone):
    phone.launches = 0
    return phone


def processes(folder):
    return sorted((p.name for p in paths.RunTree(folder).benchmark.root.glob("process-*")), key=lambda name: int(name.split("-")[1]))


def snapshot(folder, names):
    """{process: {file: (inode, bytes)}}: a process kept in place keeps its inodes."""
    benchmark = paths.RunTree(folder).benchmark.root
    return {name: {p.relative_to(benchmark / name).as_posix(): (p.stat().st_ino, p.read_bytes()) for p in (benchmark / name).rglob("*") if p.is_file()}
            for name in names}


def lines(out, prefix):
    """The lines of out, the output read once, that start with prefix."""
    return [line for line in out.splitlines() if line.startswith(prefix)]


SEVEN = {"processRepetitions": 7, "resumeBlockRuns": 2}
real_code = identity.code
FACTS = {"schemaVersion": 1, "build": {"securityPatch": "2026-10-05", "apex": {"com.android.conscrypt": 1, "com.android.art": 1}}}


def test_a_stop_in_block_3_keeps_blocks_1_and_2_and_the_result_equals_an_uninterrupted_run(tmp_path, monkeypatch, capsys):
    (tmp_path / "resumed").mkdir()
    (tmp_path / "whole").mkdir()
    rerun = Rerun(tmp_path / "resumed", monkeypatch)
    stop = stopped(rerun, SEVEN, launch=2 * 5 + 2)
    assert processes(rerun.device) == [f"process-{n}" for n in range(1, 7)]
    assert manifest_of(rerun.device)["partial"]["reason"] == "interrupted"
    before = snapshot(rerun.device, [f"process-{n}" for n in range(1, 5)])
    capsys.readouterr()
    rerun(SEVEN)
    out = capsys.readouterr().out.splitlines()
    assert "notice: resumed: kept blocks 1-2 (runs 1-4), restarting at run 5" in out
    assert stop.launches == 2 * 3 and snapshot(rerun.device, before) == before
    [aside] = rerun.aside()
    assert sorted(p.name for p in (aside / "benchmark").glob("process-*")) == ["process-5", "process-6"]
    assert not (aside / "benchmark/process-1").exists() and (aside / "manifest.yaml").is_file()

    whole = Rerun(tmp_path / "whole", monkeypatch, Phone(tmp_path / "whole"))
    whole(SEVEN)
    assert processes(rerun.device) == processes(whole.device) == [f"process-{n}" for n in range(1, 8)]
    merged = lambda folder: json.loads(paths.RunTree(folder).benchmark.json.read_text())
    assert merged(rerun.device) == merged(whole.device) and [c["id"] for c in merged(rerun.device)["cases"]] == ["a", "b"]
    assert {k: v for k, v in manifest_of(rerun.device)["files"].items() if k != "probe" and k != "trial"} == \
           {k: v for k, v in manifest_of(whole.device)["files"].items() if k != "probe" and k != "trial"}
    assert snapshot(rerun.device, processes(rerun.device)).keys() == snapshot(whole.device, processes(whole.device)).keys()
    records = sorted(p.name for p in paths.RunTree(rerun.device).benchmark.blocks.iterdir())
    assert records == [f"block-{n}.yaml" for n in range(1, 5)]


def record(folder, block):
    return yaml.safe_load(paths.RunTree(folder).benchmark.block(block).read_text())


SEVEN_FROM_5 = "notice: resumed: kept blocks 1-2 (runs 1-4), restarting at run 5"
ONE_TO_SEVEN = [f"process-{n}" for n in range(1, 8)]
TIMING = {"samples": 3, "betweenSamples": "gcAndFinalizers"}
PASSES = {"processRepetitions": 3, "resumeBlockRuns": 1, "metrics": ["TIME", "ALLOCATION"], "passes": {"timing": TIMING, "allocation": TIMING}}


def spans(*runs):
    return [{"first": first, "last": last} for first, last in runs]


def manifest_missing(rerun):
    paths.RunTree(rerun.device).manifest.unlink()


# (first run, its stop or None for a finished run, what changes before the second, second run) -> what the second run resumed
@pytest.mark.parametrize("first, stop, between, second, expect", [
    (SEVEN, {"boot": 5}, None, SEVEN, {"stopped_processes": [f"process-{n}" for n in range(1, 5)], "resumed": [SEVEN_FROM_5],
                                       "aside": 1, "aside_processes": [], "processes": ONE_TO_SEVEN, "finished": True}),
    (SEVEN, {"launch": 2 * 5 + 2}, None, {**SEVEN, "resumeBlockRuns": 10}, {
        "identity": [], "resumed": [SEVEN_FROM_5 + "; blocks of 2 runs as recorded, not run.resumeBlockRuns 10"], "launches": 2 * 3,
        "processes": ONE_TO_SEVEN, "finished": True, "sizes": [2, 2, 2, 2], "runs": spans((1, 2), (3, 4), (5, 6), (7, 7))}),
    (SEVEN, {"launch": 2 * 5 + 2}, None, {**SEVEN, "resumeBlockRuns": 3, "launchRetries": 1}, {
        "identity": ["notice: identity_changed: run.launchRetries; starting fresh"], "runs": spans((1, 3), (4, 6), (7, 7)), "sizes": [3, 3, 3]}),
    ({"processRepetitions": 3}, {"launch": 2 * 2 + 1}, None, {"processRepetitions": 3}, {
        "resumed": [], "launches": 2 * 3, "runs": spans((1, 3)), "aside": 1}),
    ({"processRepetitions": 3, "resumeBlockRuns": 1}, {"launch": 2 * 2 + 2}, None, {"processRepetitions": 3, "resumeBlockRuns": 1}, {
        "resumed": ["notice: resumed: kept blocks 1-2 (runs 1-2), restarting at run 3"], "launches": 2}),
    ({}, None, manifest_missing, {}, {"resumed": ["notice: resumed: kept block 1 (run 1), every run of it measured"], "launches": 0,
                                       "finished": True, "merged": True}),
    (SEVEN, None, None, SEVEN, {"resumed": [], "launches": 2 * 7}),
    (PASSES, {"launch": 2 * 3 + 2 * 1 + 1}, None, PASSES, {
        "resumed": ["notice: resumed: timing pass: kept blocks 1-3 (runs 1-3), every run of it measured",
                    "notice: resumed: allocation pass: kept block 1 (run 1), restarting at run 2"],
        "pass_processes": ["process-1", "process-1", "process-2", "process-2", "process-3", "process-3"],
        "top_processes": ["process-1", "process-2", "process-3"]}),
    (PASSES, {"launch": 2 * 3 + 2 * 1 + 1}, None, {**PASSES, "passes": {"allocation": TIMING, "timing": TIMING}}, {
        "identity": ["notice: identity_changed: run.passes; starting fresh"], "resumed": []}),
], ids=["a-stop-at-a-block-boundary-keeps-every-finished-block", "a-changed-block-size-resumes-in-the-recorded-size-measuring-only-the-missing",
        "a-fresh-run-blocks-in-the-configured-size", "blocks-larger-than-the-run-one-block-a-stop-in-it-keeps-nothing",
        "blocks-of-one-run-keep-every-run-before-the-stop", "one-run-one-block-kept-whole-when-only-the-manifest-was-missing",
        "a-finished-run-is-never-resumed", "passes-resume-each-from-its-own-first-unfinished-block", "the-same-passes-in-another-order-start-fresh"])
def test_a_resume(tmp_path, monkeypatch, capsys, first, stop, between, second, expect):
    rerun = Rerun(tmp_path, monkeypatch)
    if stop:
        stopped(rerun, first, **stop)
    else:
        rerun(first)
    stopped_processes = processes(rerun.device)
    if between:
        between(rerun)
    counting(rerun.phone)
    capsys.readouterr()
    rerun(second)
    out, device = capsys.readouterr().out, rerun.device
    benchmark = paths.RunTree(device).benchmark.root
    checks = {
        "stopped_processes": lambda: stopped_processes, "resumed": lambda: lines(out, "notice: resumed:"),
        "identity": lambda: [line for line in out.splitlines() if "identity_changed" in line], "launches": lambda: rerun.phone.launches,
        "aside_processes": lambda: [p.name for p in (rerun.aside()[0] / "benchmark").glob("process-*")], "aside": lambda: len(rerun.aside()),
        "processes": lambda: processes(device), "finished": lambda: paths.finished(device),
        "sizes": lambda: [record(device, n)["size"] for n in range(1, len(expect["sizes"]) + 1)],
        "runs": lambda: [record(device, n)["runs"] for n in range(1, len(expect["runs"]) + 1)],
        "merged": paths.RunTree(device).benchmark.json.is_file, "pass_processes": lambda: sorted(p.name for p in benchmark.glob("*/process-*")),
        "top_processes": lambda: sorted(p.name for p in benchmark.glob("process-*")),
    }
    assert {key: checks[key]() for key in expect} == expect


def test_a_block_record_names_its_identity_runs_boot_and_files(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch)
    rerun(SEVEN)
    third = record(rerun.device, 3)
    assert {key: third[key] for key in ("schemaVersion", "pass", "block", "runs", "repetitions", "size", "bootId", "outcome")} == {
        "schemaVersion": 4, "pass": None, "block": 3, "runs": {"first": 5, "last": 6}, "repetitions": 7, "size": 2,
        "bootId": {"start": "boot-1", "end": "boot-1"}, "outcome": "finished"}
    assert [run["folder"] for run in third["processes"]] == ["process-5", "process-6"] and third["processes"][0]["problems"] == []
    assert third["processes"][0]["relaunched"] == []
    assert sorted(third["processes"][0]["files"]) == ["benchmark.json", "benchmarkData.json", "cases/a.json", "cases/b.json", "clocks.yaml", "order.txt",
                                                         "thermal.json"]
    assert sorted(third["identity"]) == ["clean", "code", "commit", "device", "energyAcceptUnresponsive", "order", "run", "schema", "selection",
                                        "suppressErrors"]
    assert sorted(third["identity"]["code"]) == ["runner", "timed"] and len(third["identity"]["commit"]) == 40
    assert third["identity"]["run"]["resumeBlockRuns"] == 2 and third["identity"]["order"] == variant_order.chosen(4792)[1]
    assert third["identity"]["suppressErrors"] == [] and third["runId"].endswith("Z")
    assert record(rerun.device, 4)["runs"] == {"first": 7, "last": 7}


@pytest.mark.parametrize("change, named", [
    (lambda monkeypatch: {"launchRetries": 1}, "run.launchRetries"),
    (lambda monkeypatch: {"orderSeed": 7}, "order, run.orderSeed"),
    (lambda monkeypatch: monkeypatch.setattr(test_rerun_safety, "FLAGS", {**test_rerun_safety.FLAGS, "suppress_errors": "UNLOCKED"}) or {},
     "suppressErrors"),
    (lambda monkeypatch: monkeypatch.setattr(test_rerun_safety, "FACTS", {**FACTS, "build": {**FACTS["build"], "securityPatch": "2026-11-05"}}) or {},
     "device.build.securityPatch"),
    (lambda monkeypatch: monkeypatch.setattr(test_rerun_safety, "FACTS", {**FACTS, "build": {**FACTS["build"], "apex": {**FACTS["build"]["apex"],
                                                                                                                  "com.android.art": 2}}}) or {},
     "device.build.apex.com.android.art"),
    (lambda monkeypatch: monkeypatch.setattr(test_rerun_safety, "FACTS", {"schemaVersion": 1}) or {}, "device.build"),
    (lambda monkeypatch: monkeypatch.setattr(identity, "code", lambda: {**real_code(), "runner": "edited"}) or {}, "code.runner"),
    (lambda monkeypatch: monkeypatch.setattr(identity, "code", lambda: {**real_code(), "timed": "edited"}) or {}, "code.timed"),
    (lambda monkeypatch: monkeypatch.setattr(test_rerun_safety, "PROBE", {**PROBE, "runtime": {**PROBE["runtime"], "release": "17.1"}}) or {},
     "device.release"),
], ids=["launch-retries", "order-seed", "suppressed-errors", "security-patch", "apex-version", "build-facts-missing", "runner-code", "timed-code",
        "release"])
def test_a_changed_identity_starts_fresh_and_names_what_changed(tmp_path, monkeypatch, capsys, change, named):
    monkeypatch.setattr(test_rerun_safety, "FACTS", FACTS)
    rerun = Rerun(tmp_path, monkeypatch)
    stop = stopped(rerun, SEVEN, launch=2 * 5 + 2)
    capsys.readouterr()
    rerun({**SEVEN, **change(monkeypatch)})
    assert lines(capsys.readouterr().out, "notice: identity_changed") == [f"notice: identity_changed: {named}; starting fresh"]
    assert stop.launches == 2 * 7
    [aside] = rerun.aside()
    assert [f"process-{n}" for n in range(1, 7)] == sorted((p.name for p in (aside / "benchmark").glob("process-*")), key=lambda n: int(n[8:]))


def test_a_kept_block_of_another_size_than_block_1_is_measured_again(tmp_path, monkeypatch, capsys):
    import shutil
    (tmp_path / "mixed").mkdir()
    (tmp_path / "five").mkdir()
    five = Rerun(tmp_path / "five", monkeypatch, Phone(tmp_path / "five"))
    five({**SEVEN, "resumeBlockRuns": 5})
    rerun = Rerun(tmp_path / "mixed", monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 3 + 1)
    benchmark, copied = paths.RunTree(rerun.device).benchmark, paths.RunTree(five.device).benchmark
    for name in ("process-6", "process-7"):
        shutil.copytree(copied.root / name, benchmark.root / name)
    shutil.copy(copied.block(2), benchmark.block(2))
    capsys.readouterr()
    stop = counting(rerun.phone)
    rerun(SEVEN)
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("notice: block_unverified")] == [
        f"notice: block_unverified: {benchmark.block(2)}: its size 5 differs from block 1's 2; it and every later block of this pass are measured again"]
    assert "notice: resumed: kept block 1 (runs 1-2), restarting at run 3" in out
    assert stop.launches == 2 * 5 and [record(rerun.device, n)["runs"]["first"] for n in range(1, 5)] == [1, 3, 5, 7]


def test_a_kept_runs_changed_case_file_is_rejected_and_only_that_case_launched_again_in_it(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 6 + 1)
    paths.RunTree(rerun.device).benchmark.process(3).case("a").write_text("{}")
    stop = counting(rerun.phone)
    capsys.readouterr()
    rerun(SEVEN)
    out = capsys.readouterr().out.splitlines()
    assert out.index("notice: resumed: kept blocks 1-3 (runs 1-6), restarting at run 7") < out.index("redo:      run 3: a (result_mismatch)") < \
        next(n for n, line in enumerate(out) if line.startswith("measure:"))
    assert not [line for line in out if "block_unverified" in line] and stop.launches == 1 + 2
    # the run never measured comes first, then the measured cell a rule marks wrong
    assert [named for _test, named in rerun.phone.ran[-3:]] == ["a", "b", "a"]
    entry = record(rerun.device, 2)["processes"][0]
    assert entry["repetition"] == 3 and entry["relaunched"] == [{"case": "a", "attempt": 1, "code": "result_mismatch"}] and entry["findings"] == []
    [rejected] = paths.RunTree(rerun.device).rejected.iterdir()
    assert (rejected / "process-3/a.json").read_text() == "{}"
    validation = yaml.safe_load(paths.RunTree(rerun.device).validation.read_text())["runs"]
    assert validation["process-3"]["checkedBy"] == "block_end" and validation["process-1"]["checkedBy"] == "restart"
    assert paths.finished(rerun.device) and json.loads(paths.RunTree(rerun.device).benchmark.process(3).case("a").read_text())["benchmarks"]
    process = paths.RunTree(rerun.device).benchmark.process(3)
    assert sorted(json.loads(process.thermal.read_text())["cases"]) == ["a", "b"] and sorted(yaml.safe_load(process.clocks.read_text())["cases"]) == ["a", "b"]
    assert [b["name"] for b in json.loads(process.data.read_text())["benchmarks"]] == ["measure[a]", "measure[b]"]


def test_a_kept_runs_changed_run_file_is_measured_again_with_every_block_after_it(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 6 + 1)
    paths.RunTree(rerun.device).benchmark.process(3).json.write_text("{}")
    capsys.readouterr()
    rerun(SEVEN)
    out = capsys.readouterr().out.splitlines()
    assert [line.split(": ")[2] for line in out if line.startswith("notice: block_unverified")] == [str(paths.RunTree(rerun.device).benchmark.block(2))]
    assert "process-3: files_differ: benchmark.json: its digest differs" in next(line for line in out if "block_unverified" in line)
    assert "notice: resumed: kept block 1 (runs 1-2), restarting at run 3" in out


def test_a_restart_inside_a_block_records_it_unfinished_and_a_rerun_measures_it_again(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    boot_id = rerun.phone.boot_id
    reads = iter(["boot-1", "boot-1", "boot-1", "boot-2"])
    monkeypatch.setattr(rerun.phone, "boot_id", lambda: next(reads, None) or boot_id())
    rerun.phone.boot = "boot-2"
    rerun({"processRepetitions": 4, "resumeBlockRuns": 2})
    assert record(rerun.device, 2)["outcome"] == "boot_changed"
    assert "boot_changed: block 2" in manifest_of(rerun.device)["problems"][0]
    paths.RunTree(rerun.device).manifest.unlink()
    capsys.readouterr()
    rerun({"processRepetitions": 4, "resumeBlockRuns": 2})
    out = capsys.readouterr().out.splitlines()
    assert any("block_unverified" in line and "outcome boot_changed" in line for line in out)
    assert "notice: resumed: kept block 1 (runs 1-2), restarting at run 3" in out


def test_a_kept_run_brings_its_problem_lines_so_the_manifest_equals_an_uninterrupted_one(tmp_path, monkeypatch):
    (tmp_path / "resumed").mkdir()
    (tmp_path / "whole").mkdir()
    four = {"processRepetitions": 4, "resumeBlockRuns": 2}
    rerun = Rerun(tmp_path / "resumed", monkeypatch, Phone(tmp_path / "resumed", crash={"b"}))
    stopped(rerun, four, launch=2 * 3 + 1)
    rerun(four)
    whole = Rerun(tmp_path / "whole", monkeypatch, Phone(tmp_path / "whole", crash={"b"}))
    whole(four)
    problems = manifest_of(rerun.device)["problems"]
    assert problems == manifest_of(whole.device)["problems"] and sum("case_failed: b" in line for line in problems) == 1
    kept = [run["problems"] for block in (1, 2) for run in record(rerun.device, block)["processes"]]
    assert kept == [[problems[0]]] * 4
    # a case given up is absent: the rerun launches it again in the kept runs, and its one failed entry is the latest
    entries = [run for block in (1, 2) for run in record(rerun.device, block)["processes"]]
    assert [[entry["case"] for entry in run["failed"]] for run in entries] == [["b"]] * 4
    assert [any(entry["case"] == "b" for entry in run["relaunched"]) for run in entries] == [True, True, False, False]


def test_a_new_fingerprint_is_another_device_folder_and_the_stopped_one_stays_as_it_was(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 5 + 2)
    [stopped_folder] = [p for p in rerun.root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    before = sorted(p.relative_to(stopped_folder).as_posix() for p in stopped_folder.rglob("*"))
    monkeypatch.setattr(test_rerun_safety, "PROBE", {**PROBE, "runtime": {**PROBE["runtime"], "fingerprint": "fake/other/build"}})
    capsys.readouterr()
    rerun(SEVEN)
    out = capsys.readouterr().out
    assert not lines(out, "notice: resumed:") and not lines(out, "notice: identity_changed")
    assert sorted(p.relative_to(stopped_folder).as_posix() for p in stopped_folder.rglob("*")) == before
    assert len([p for p in rerun.root.iterdir() if p.is_dir() and not p.name.startswith(".")]) == 2


def test_the_same_build_facts_and_suppressed_errors_resume(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(test_rerun_safety, "FACTS", FACTS)
    monkeypatch.setattr(test_rerun_safety, "FLAGS", {**test_rerun_safety.FLAGS, "suppress_errors": "UNLOCKED,EMULATOR"})
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 5 + 2)
    monkeypatch.setattr(test_rerun_safety, "FLAGS", {**test_rerun_safety.FLAGS, "suppress_errors": "EMULATOR, UNLOCKED"})
    capsys.readouterr()
    rerun(SEVEN)
    assert lines(capsys.readouterr().out, "notice: resumed:") == ["notice: resumed: kept blocks 1-2 (runs 1-4), restarting at run 5"]
    assert record(rerun.device, 1)["identity"]["device"]["build"] == FACTS["build"]
    assert record(rerun.device, 1)["identity"]["suppressErrors"] == ["EMULATOR", "UNLOCKED"]


def test_os_litter_in_a_kept_run_and_beside_its_records_does_not_unverify_it(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 5 + 2)
    benchmark = paths.RunTree(rerun.device).benchmark
    for litter in (benchmark.process(1).root / ".DS_Store", benchmark.process(3).cases / "._a.json", benchmark.blocks / ".DS_Store",
                   benchmark.root / "Thumbs.db"):
        litter.write_bytes(b"\0\1")
    capsys.readouterr()
    rerun(SEVEN)
    out = capsys.readouterr().out.splitlines()
    assert "notice: resumed: kept blocks 1-2 (runs 1-4), restarting at run 5" in out and not [line for line in out if "block_unverified" in line]
    assert ".DS_Store" not in record(rerun.device, 1)["processes"][0]["files"]


def test_another_commit_of_the_same_code_resumes_and_the_manifest_run_is_every_block_identity(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 5 + 2)
    real = run_record.checkout
    monkeypatch.setattr(run_record, "checkout", lambda: {**real(), "commit": "0" * 40, "clean": False})
    capsys.readouterr()
    rerun(SEVEN)
    assert not lines(capsys.readouterr().out, "notice: identity_changed")
    run = manifest_of(rerun.device)["run"]
    assert run["commit"] == "0" * 40 and run == record(rerun.device, 3)["identity"]
    assert run_record.changed(record(rerun.device, 1)["identity"], run) == []


def test_the_manifest_names_the_kept_blocks_and_the_run_that_measured_them(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 5 + 2)
    earlier = record(rerun.device, 1)["runId"]
    assert "resumed" not in manifest_of(rerun.device)
    rerun(SEVEN)
    assert manifest_of(rerun.device)["resumed"] == [{"pass": None, "blocks": "1-2", "runs": "1-4", "runIds": [earlier]}]
    assert earlier and record(rerun.device, 3)["runId"] not in (None, earlier)


def test_a_second_resume_names_each_run_that_measured_a_kept_block(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 3 + 2)
    stopped(rerun, SEVEN, launch=2 * 2 + 2)
    assert manifest_of(rerun.device)["resumed"][0]["blocks"] == "1" and "partial" in manifest_of(rerun.device)
    rerun(SEVEN)
    first, second = record(rerun.device, 1)["runId"], record(rerun.device, 2)["runId"]
    assert first != second and manifest_of(rerun.device)["resumed"] == [{"pass": None, "blocks": "1-2", "runs": "1-4", "runIds": [first, second]}]


def test_an_old_format_record_starts_fresh_naming_the_schema(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, SEVEN, launch=2 * 5 + 2)
    for path in paths.RunTree(rerun.device).benchmark.block_records():
        old = yaml.safe_load(path.read_text())
        old["schemaVersion"], old["identity"]["schema"] = 1, 1
        del old["identity"]["suppressErrors"], old["runId"]
        path.write_text(yaml.safe_dump(old))
    capsys.readouterr()
    rerun(SEVEN)
    assert lines(capsys.readouterr().out, "notice: identity_changed") == ["notice: identity_changed: schema, suppressErrors; starting fresh"]


def test_a_block_record_lists_each_launch_again_with_the_code_that_caused_it(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch, Phone(tmp_path, crash={"b"}))
    rerun({"launchRetries": 1})
    first = record(rerun.device, 1)["processes"][0]
    assert first["relaunched"] == [{"case": "b", "attempt": 1, "code": "crash"}]
    assert first["failed"] == [{"case": "b", "code": "crash", "class": "crash", "detail": "INSTRUMENTATION_RESULT: shortMsg=Process crashed."}]


def test_block_end_records_each_runs_findings_and_validation_yaml_holds_the_last_check_of_every_run(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch)
    rerun({"processRepetitions": 3, "resumeBlockRuns": 2})
    assert [run["findings"] for run in record(rerun.device, 1)["processes"]] == [[], []]
    validation = yaml.safe_load(paths.RunTree(rerun.device).validation.read_text())
    assert validation == {"schemaVersion": 1, "runs": {f"process-{n}": {"checkedBy": "block_end", "fails": 0, "findings": []} for n in (1, 2, 3)}}


ENERGY_THREE = MEASURED | {"processRepetitions": 3, "resumeBlockRuns": 1}
# energy pass launches: process 1 sizes both cases (3, then 75 samples each), later processes launch each case once at 75
ENERGY_LAUNCHES = (4, 2, 2)


def invocations(monkeypatch):
    """energy.json per invocation: the start reading's, or the redo's after the end reading; each case names the invocation that read it."""
    count = [0]
    preflight = Energy.preflight

    def counted(self, *arguments):
        count[0] += 1
        return preflight(self, *arguments)

    def joules(self, *paths_given, rails=()):
        self.phone.log.append("joules")
        out, redo = paths_given[-1], "energy-redo" in str(paths_given[-1])
        out.write_text(json.dumps({"idleBaseline": "interpolated" if redo else "idle_start_only", "cases": {c: {"by": count[0]} for c in ("a", "b")}}))
    monkeypatch.setattr(Energy, "preflight", counted)
    monkeypatch.setattr(Energy, "joules", joules)


def energy_of(rerun, process):
    return json.loads((paths.RunTree(rerun.device).benchmark.root / f"energy/process-{process}/energy.json").read_text())


def test_a_resume_reads_energy_again_only_for_the_processes_it_measured_and_kept_ones_keep_their_energy_and_idle(tmp_path, monkeypatch):
    invocations(monkeypatch)
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, ENERGY_THREE, launch=sum(ENERGY_LAUNCHES[:2]) + 1)
    kept = [energy_of(rerun, n) for n in (1, 2)]
    rerun(ENERGY_THREE)
    assert [energy_of(rerun, n) for n in (1, 2)] == kept and kept[0]["idleBaseline"] == "idle_start_only"
    assert energy_of(rerun, 3) == {"idleBaseline": "interpolated", "cases": {"a": {"by": 2}, "b": {"by": 2}}}
    assert "idle_start_only" not in " ".join(manifest_of(rerun.device).get("problems") or [])


def test_a_kept_energy_run_failing_one_case_measures_that_case_again_and_keeps_the_others_energy(tmp_path, monkeypatch, capsys):
    invocations(monkeypatch)
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, ENERGY_THREE, launch=sum(ENERGY_LAUNCHES) + 1)
    kept = [energy_of(rerun, n) for n in (1, 3)]
    paths.RunTree(rerun.device).benchmark.root.joinpath("energy/process-2/cases/a.json").write_text("{}")
    since = len(rerun.phone.ran)
    capsys.readouterr()
    rerun(ENERGY_THREE)
    out = capsys.readouterr().out
    assert "notice: resumed: energy pass: kept blocks 1-3 (runs 1-3), every run of it measured" in lines(out, "notice: resumed:")
    assert "redo:      energy pass: run 2: a (result_mismatch)" in out.splitlines()
    assert [energy_of(rerun, n) for n in (1, 3)] == kept and kept[0]["idleBaseline"] == "idle_start_only"
    # a stands on this run's idle line, b on the earlier run's: the file says mixed
    assert energy_of(rerun, 2) == {"idleBaseline": "mixed", "cases": {"a": {"by": 2}, "b": {"by": 1}}}
    assert [named for test, named in rerun.phone.ran[since:] if test == "CryptoBenchmark"][0] == "a"


def energy_samples(phone, since=0):
    return [int(a[a.index("cryptobench.samples") + 1]) for a in phone.arguments[since:] if a[a.index("cryptobench.pass") + 1] == "energy"]


def judged(monkeypatch, invalid):
    """energy.json per call: case a invalid (rails_gap) while invalid(folder, its call number in that folder, the end reading's call) holds,
    b always valid; returns {folder: the rails files each call read}."""
    calls, read = {}, {}

    def joules(self, *paths_given, rails=()):
        out = paths_given[-1]
        final = out.parent.name == "energy-redo"
        folder = out.parent.parent if final else out.parent
        calls[folder.name] = calls.get(folder.name, 0) + 1
        bad = invalid(folder.name, calls[folder.name], final)
        read.setdefault(folder.name, []).append([path.name for path in rails])
        out.write_text(json.dumps({"cases": {"a": {"valid": not bad, "invalid": ["rails_gap"] if bad else []}, "b": {"valid": True, "invalid": []}}}))
    monkeypatch.setattr(Energy, "joules", joules)
    return read


def absent_a(reruns=0):
    return [{"pass": "energy", "run": run, "case": "a", "code": "energy_case_invalid", "reruns": reruns} for run in (1, 2, 3)]


ABSENT_A = absent_a()
# (when case a's window is invalid) -> per energy run: the relaunch codes, its record's fails, a's final validity; the absent cells
REMEASURE = [
    ("an-invalid-window-is-measured-again-before-the-next-run", lambda folder, call, _final: folder == "process-1" and call == 1,
     [["energy_case_invalid"], [], []], [0, 0, 0], [True] * 3, []),
    ("invalid-in-every-run-measured-again-once-each-left-absent-the-run-unfinished", lambda _folder, _call, _final: True,
     [["energy_case_invalid"]] * 3, [1, 1, 1], [False] * 3, ABSENT_A),
    ("the-end-reading-s-judgment-is-the-record-s-a-case-it-fails-is-absent", lambda _folder, _call, final: final,
     [[], [], []], [1, 1, 1], [False] * 3, ABSENT_A),
    ("a-case-the-end-reading-finds-valid-is-not-absent", lambda _folder, _call, final: not final,
     [["energy_case_invalid"]] * 3, [0, 0, 0], [True] * 3, []),
]


@pytest.mark.parametrize("invalid, codes, fails, valid, absent", [row[1:] for row in REMEASURE], ids=[row[0] for row in REMEASURE])
def test_a_window_a_rule_marks_wrong_after_the_hooks_is_measured_again_in_its_run(tmp_path, monkeypatch, invalid, codes, fails, valid, absent):
    judged(monkeypatch, invalid)
    rerun = Rerun(tmp_path, monkeypatch)
    rerun(ENERGY_THREE)
    folder = paths.RunTree(rerun.device).benchmark.root / "energy"
    runs = [run for block in sorted(blocks.recorded(folder)) for run in blocks.recorded(folder)[block]["processes"]]
    assert [[entry["code"] for entry in run["relaunched"] if entry["code"] != "short_window"] for run in runs] == codes
    assert [sum(finding["severity"] == "fail" for finding in run["findings"]) for run in runs] == fails
    assert [json.loads((folder / run["folder"] / "energy.json").read_text())["cases"]["a"]["valid"] for run in runs] == valid
    assert all(run["files"] == blocks.run_files(folder / run["folder"], folder) for run in runs)
    manifest = manifest_of(rerun.device)
    assert manifest.get("absent", []) == absent and "partial" not in manifest and paths.finished(rerun.device)


# (each rerun after a first run that left case a absent: stopped at that launch, or None for a whole one) -> the absent: entries after each,
# the cases each whole one launched, and the rails sessions the last one's energy of process-1 read
RERUNS = [
    ("each-whole-rerun-that-leaves-them-counts-one-more", [None, None], [absent_a(1), absent_a(2)], [{"a"}, {"a"}], {("rails-4.pftrace",)}),
    ("a-stopped-rerun-keeps-the-entries-it-read-and-its-runs-as-recorded-so-the-next-counts-on", [1, None], [ABSENT_A, absent_a(1)], [None, {"a"}], None),
]


@pytest.mark.parametrize("stops, absent, launched, rails", [row[1:] for row in RERUNS], ids=[row[0] for row in RERUNS])
def test_a_rerun_of_a_run_that_ended_with_absent_cells_launches_exactly_those_and_counts_each_rerun_that_left_them(tmp_path, monkeypatch, capsys,
                                                                                                                stops, absent, launched, rails):
    read = judged(monkeypatch, lambda _folder, _call, _final: True)
    rerun = Rerun(tmp_path, monkeypatch)
    rerun(ENERGY_THREE)
    # the run's own remeasure adds a rails session the folder's energy reads with the first
    assert read["process-1"][-1] == ["rails.pftrace", "rails-2.pftrace"]
    for stop, entries, cases in zip(stops, absent, launched):
        since, read["process-1"] = len(rerun.phone.ran), []
        capsys.readouterr()
        stopped(rerun, ENERGY_THREE, launch=stop) if stop else rerun(ENERGY_THREE)
        manifest = manifest_of(rerun.device)
        assert (manifest["absent"], "partial" in manifest) == (entries, stop is not None)
        if stop is None:
            assert {named for test, named in rerun.phone.ran[since:] if test == "CryptoBenchmark"} == cases
            assert lines(capsys.readouterr().out, "warning: run_incomplete:") == [
                "warning: run_incomplete: 3 absent cells (energy: 3), listed in manifest.yaml absent; a rerun with the same identity measures them; "
                f"3 still absent after earlier reruns, up to {entries[0]['reruns']}"]
    # each rerun reads only the session it recorded: the other cases keep their earlier entries
    assert rails is None or set(map(tuple, read["process-1"])) == rails


CHECKED = yaml.safe_dump({"summary": {"cases": 1, "outcomes": {"pass": 1}, "oracles": {}}, "cases": [{"id": "a", "outcome": "pass"}]})


def checked_beside(rerun, monkeypatch):
    monkeypatch.setattr(check, "on_device", lambda *arguments: written(paths.CheckFolder(arguments[-1]).result, CHECKED))
    monkeypatch.setattr(check.answers, "write_known_answers", lambda effective, *_rest: written(paths.Configuration.holding(effective).known_answers, "{}"))
    rerun(check=True)
    tree = paths.RunTree(rerun.device)
    return manifest_of(rerun.device)["files"]["check"], tree.superseded.exists(), manifest_of(rerun.device)["absent"] == ABSENT_A


def filled(rerun, _monkeypatch):
    since = len(rerun.phone.ran)
    rerun.valid[0] = True
    rerun(ENERGY_THREE)
    return {named for test, named in rerun.phone.ran[since:] if test == "CryptoBenchmark"}, "absent" in manifest_of(rerun.device)


# what a reader or a run does with a finished run that left absent cells -> what it gives
FINISHED_WITH_ABSENT = [
    ("a-same-identity-rerun-fills-them", filled, ({"a"}, False)),
    ("check-publishes-beside-it", checked_beside, ("check/check.yaml", False, True)),
    ("devices-lists-it", lambda rerun, _m: paths.Results(rerun.root).devices() == [rerun.device.name], True),
    ("perf-repair-selects-it", lambda rerun, _m: select_device(rerun.root, None) == rerun.device, True),
    ("perf-repair-takes-it-as-device-results", lambda rerun, _m: (fill_device_results(None, flagged(rerun.device)) or True), True),
    ("it-is-not-complete", lambda rerun, _m: (paths.finished(rerun.device), absent_entries.complete(rerun.device)), (True, False)),
]


def flagged(folder):
    return types.SimpleNamespace(device_results=folder)


@pytest.mark.parametrize("act, gives", [row[1:] for row in FINISHED_WITH_ABSENT], ids=[row[0] for row in FINISHED_WITH_ABSENT])
def test_a_run_that_reached_its_end_with_absent_cells_is_finished(tmp_path, monkeypatch, act, gives):
    valid = [False]
    judged(monkeypatch, lambda _folder, _call, _final: not valid[0])
    rerun = Rerun(tmp_path, monkeypatch)
    rerun.valid = valid
    rerun(ENERGY_THREE)
    assert manifest_of(rerun.device)["absent"] == ABSENT_A
    assert act(rerun, monkeypatch) == gives


EIGHT, CRASHED = tuple(f"c{n}" for n in range(1, 9)), ("c3", "c6")
TWO_RUNS = {"processRepetitions": 2, "resumeBlockRuns": 1}
WARM = {**TWO_RUNS, "warmup": {"iterations": 5, "jobs": [], "cases": 3}}


def plan_of(rerun):
    return {case["id"]: case for case in yaml.safe_load(paths.RunTree(rerun.device).preparation.prepared.read_text())["cases"]}


def unprepared(rerun, case):
    """case's entry in the kept plan as a listing writes it: no conversion can read it."""
    plan = paths.RunTree(rerun.device).preparation.prepared
    document = yaml.safe_load(plan.read_text())
    document["cases"] = [{k: v for k, v in entry.items() if k != "resolvedParameters" or entry["id"] != case} for entry in document["cases"]]
    plan.write_text(yaml.safe_dump(document, sort_keys=False))


def converted_cases(rerun):
    benchmark = paths.RunTree(rerun.device).benchmark.root
    return [sorted(c["id"] for c in json.loads((benchmark / f"process-{n}/benchmark.json").read_text())["cases"]) for n in (1, 2)]


def as_recorded(rerun):
    """Every kept run's files are what its block record names."""
    benchmark = paths.RunTree(rerun.device).benchmark.root
    return all(run["files"] == blocks.run_files(benchmark / run["folder"], benchmark)
               for record in blocks.recorded(benchmark).values() for run in record["processes"])


def whole(rerun, settings):
    rerun(settings)


def stopped_at_launch(rerun, settings):
    stopped(rerun, settings, launch=1)


def failing_conversion(rerun, settings):
    rerun.phone.convert_fails = lambda _words: True
    with pytest.raises(CommandError, match="nothing_converted"):
        rerun(settings)


GIVEN_UP = sorted(set(EIGHT) - set(CRASHED))
PUSHED = "adb push prepared.yaml skipped.yaml"
# a rerun of a run whose two runs gave up on c3 and c6: (its settings, the kept plan's damage, the rerun) -> each run's converted cases after it,
# the manifest's absent (run, case, code) cells; every row: a redo launches on the kept plan pushed, never a listing, and the kept entries stay
REDOS = [
    ("a-whole-redo-converts-every-case-on-the-kept-plan", TWO_RUNS, None, whole, [list(EIGHT)] * 2, []),
    ("the-warm-up-s-listing-never-reaches-the-kept-plan", WARM, None, whole, [list(EIGHT)] * 2, []),
    ("a-redo-stopped-at-its-launch-leaves-each-kept-run-as-recorded", TWO_RUNS, None, stopped_at_launch, [GIVEN_UP] * 2,
     [(run, case, "crash") for run in (1, 2) for case in CRASHED]),
    ("a-redo-whose-conversion-fails-leaves-each-kept-run-as-recorded", TWO_RUNS, None, failing_conversion, [GIVEN_UP] * 2,
     [(run, case, "crash") for run in (1, 2) for case in CRASHED]),
    ("a-kept-case-its-plan-cannot-convert-is-absent-by-its-code", TWO_RUNS, "c1", whole, [sorted(set(EIGHT) - {"c1"})] * 2,
     [(1, "c1", "not_converted"), (2, "c1", "not_converted")]),
]


@pytest.mark.parametrize("settings, damaged, redo, cases, absent", [row[1:] for row in REDOS], ids=[row[0] for row in REDOS])
def test_a_redo_in_a_kept_run_keeps_its_plan_and_its_cases_and_leaves_it_as_recorded_until_it_succeeds(tmp_path, monkeypatch, settings, damaged,
                                                                                                         redo, cases, absent):
    rerun = Rerun(tmp_path, monkeypatch, Phone(tmp_path, cases=EIGHT, crash=CRASHED))
    rerun(settings)
    rerun.phone.crash = set()
    if damaged:
        unprepared(rerun, damaged)
    kept, since = plan_of(rerun), len(rerun.phone.log)
    redo(rerun, settings)
    steps = [step for step in rerun.phone.log[since:] if step in ("clear", "list CryptoBenchmark", PUSHED) or step.startswith("instrument CryptoBenchmark")]
    pushed = steps.index(PUSHED)
    assert steps[pushed - 1] == "clear" and "list CryptoBenchmark" not in steps[pushed:]
    assert {case: plan_of(rerun)[case] for case in kept if case not in CRASHED} == {case: entry for case, entry in kept.items() if case not in CRASHED}
    assert converted_cases(rerun) == cases and as_recorded(rerun)
    assert [(entry["run"], entry["case"], entry["code"]) for entry in manifest_of(rerun.device).get("absent", [])] == absent


def test_a_resume_launches_the_cases_kept_processes_sized_at_their_count(tmp_path, monkeypatch):
    rerun = Rerun(tmp_path, monkeypatch)
    stopped(rerun, ENERGY_THREE, launch=sum(ENERGY_LAUNCHES[:2]) + 1)
    assert energy_samples(rerun.phone) == [3, 75, 3, 75, 75, 75]
    since = len(rerun.phone.arguments)
    rerun(ENERGY_THREE)
    assert energy_samples(rerun.phone, since) == [75, 75]
    folder = paths.RunTree(rerun.device).benchmark.root / "energy"
    counts = [{c: e.get("relaunched", e)["samples"] for c, e in yaml.safe_load((folder / f"process-{n}/energy-samples.yaml").read_text())["cases"].items()}
              for n in (1, 2, 3)]
    assert counts == [{"a": 75, "b": 75}] * 3


def test_a_kept_block_s_problem_lines_are_its_runs_and_a_resume_replays_them_into_the_manifest(tmp_path, monkeypatch, golden):
    rerun = Rerun(tmp_path, monkeypatch, Phone(tmp_path, cases=("a", "b"), crash=("b",)))
    stopped(rerun, {"processRepetitions": 3, "resumeBlockRuns": 2}, boot=3)
    kept = {f"block-{block}": [run["problems"] for run in record(rerun.device, block)["processes"]] for block in (1,)}
    rerun({"processRepetitions": 3, "resumeBlockRuns": 2})
    shown = {**kept, "block-2": [run["problems"] for run in record(rerun.device, 2)["processes"]], "manifest": manifest_of(rerun.device)["problems"]}
    golden("blocks_resumed.yaml", shown)


class UnpinnedPhone(Phone):
    """Case a's core pin failed in every process."""

    def pulled(self, remote, local, check):
        if remote.endswith(paths.CPU_PINS):
            pathlib.Path(local).write_text("a: {failed: sched_setaffinity EINVAL}\n")
            return OK
        return super().pulled(remote, local, check)


def test_a_block_s_problem_lines_mix_failures_and_notices_in_the_order_they_were_logged(tmp_path, monkeypatch, golden):
    rerun = Rerun(tmp_path, monkeypatch, UnpinnedPhone(tmp_path, cases=("a", "crash", "b"), crash=("crash",)))
    rerun({"processRepetitions": 2, "resumeBlockRuns": 1})
    shown = {f"block-{block}": [entry["problems"] for entry in record(rerun.device, block)["processes"]] for block in (1, 2)}
    shown["manifest"] = manifest_of(rerun.device)["problems"]
    golden("blocks_mixed.yaml", shown)


def test_a_record_of_the_older_schema_is_refused_loudly_and_its_pass_measured_fresh(tmp_path, monkeypatch, capsys):
    rerun = Rerun(tmp_path, monkeypatch)
    rerun({"processRepetitions": 4, "resumeBlockRuns": 2})
    for block in (1, 2):
        path = paths.RunTree(rerun.device).benchmark.block(block)
        old = yaml.safe_load(path.read_text())
        old["schemaVersion"] = 3
        path.write_text(yaml.safe_dump(old))
    paths.RunTree(rerun.device).manifest.unlink()
    capsys.readouterr()
    rerun({"processRepetitions": 4, "resumeBlockRuns": 2})
    out = capsys.readouterr().out.splitlines()
    assert any("block_unverified" in line and "unsupported_schema_version: block record: 3, this build reads 4; audit it from its freeze" in line
               for line in out)
    assert not [line for line in out if line.startswith("notice: resumed:")]
