"""pipeline.py's log: a run's records reach crypto.log and events.jsonl beside its manifest, its failure line among them; the tty level is a flag."""
import json
import pathlib
import logging
import re
import os
import subprocess
import sys
from pathlib import Path

import pytest

import pipeline
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.emit import LOGGER
from cryptobench.shared.log.flags import LEVEL_ENV
from cryptobench.shared.log.tty import TTY
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.paths import UNIT_CRYPTO_LOG, KEPT_CRYPTO_LOG, RunTree
from cryptobench.shared.results import layout

PIPELINE = Path(pipeline.__file__)


@pytest.fixture
def restored(monkeypatch):
    monkeypatch.delenv(log_attach.RUN_ENV, raising=False)
    root = logging.getLogger(log_attach.LIBRARY_ROOT)
    kept = [(list(lg.handlers), lg.level) for lg in (root, LOGGER)] + [TTY.level]
    yield
    log_attach.SINK.close()
    for lg, (handlers, level) in zip((root, LOGGER), kept):
        lg.handlers[:], lg.level = handlers, level
    TTY.level = kept[-1]


def test_a_failed_run_logs_its_notice_its_data_line_and_its_error_line_beside_its_folder(tmp_path, monkeypatch, capsys, restored):
    def main():
        process_log.coded("plan_not_pulled: adb lost")
        layout.announce(tmp_path)
        raise CommandError("refused_plan: metrics [ALLOCATION]")

    monkeypatch.setattr(pipeline, "main", main)
    with pytest.raises(SystemExit):
        pipeline.logged()
    assert capsys.readouterr() == (f"notice: plan_not_pulled: adb lost\nresults:   {tmp_path}\n", "error: refused_plan: metrics [ALLOCATION]\n")
    lines = [line.split(" ", 1)[1] for line in (tmp_path / UNIT_CRYPTO_LOG).read_text().splitlines()]
    assert re.fullmatch(r"\[info\] run \S+ started: .+", lines[0]) and lines[1:4] == [
        "[notice] plan_not_pulled: adb lost", f"[info] results:   {tmp_path}", "[error] refused_plan: metrics [ALLOCATION]"]
    assert re.fullmatch(r"\[info\] run \S+ ended: failed in \d+\.\ds", lines[4]) and len(lines) == 5
    events = [json.loads(line) for line in RunTree(tmp_path).log.events.read_text().splitlines()]
    assert [e["event"] for e in events] == ["run_start", "log", "log", "log", "run_end"] and events[-1]["outcome"] == "failed"


def test_a_run_whose_parent_names_its_run_joins_it(tmp_path, monkeypatch, restored):
    monkeypatch.setenv(log_attach.RUN_ENV, f"20260101T000000Z-abcdef {os.getppid()} ")
    monkeypatch.setattr(pipeline, "main", lambda: layout.announce(tmp_path) or process_log.coded("plan_not_pulled: adb lost"))
    pipeline.logged()
    events = [json.loads(line) for line in RunTree(tmp_path).log.events.read_text().splitlines()]
    assert [(e["event"], e["run"]) for e in events] == [("log", "20260101T000000Z-abcdef")] * 2


def run(tmp_path, *flags, env=None):
    return subprocess.run([sys.executable, str(PIPELINE), "--check-session", str(tmp_path / "absent.yaml"), *flags],
                          capture_output=True, text=True, env={**os.environ, **(env or {})}, timeout=60)


def test_an_invalid_inherited_level_is_one_coded_refusal(tmp_path):
    done = run(tmp_path, env={LEVEL_ENV: "loud"})
    assert done.returncode == 2 and done.stderr.splitlines()[-1].endswith(
        f"error: log_level_invalid: {LEVEL_ENV}: 'loud' is not one of debug, info, notice, warn, error")


def test_quiet_and_a_level_are_one_choice(tmp_path):
    done = run(tmp_path, "-q", "--log-level", "debug")
    assert done.returncode == 2 and "not allowed with argument" in done.stderr


def test_a_session_s_debug_lines_reach_its_run_log(tmp_path, monkeypatch, restored):
    from cryptobench.pipeline.orchestrator.run import Session

    def main():
        log_attach.bind(tmp_path)
        Session(tmp_path, "s").log("worker_started", "pipeline.py --bench", "host", "tier1")
        Session(tmp_path, "s").log("worker_ended", "finished: results/dev-host/tier1", "host", "tier1")

    monkeypatch.setattr(pipeline, "main", main)
    pipeline.logged()
    lines = [line.split(" ", 1)[1] for line in (tmp_path / UNIT_CRYPTO_LOG).read_text().splitlines()]
    assert "[debug] worker_started: host tier1: pipeline.py --bench" in lines
    assert "[debug] worker_ended: host tier1: finished: results/dev-host/tier1" in lines


def test_a_rerun_moves_the_earlier_crypto_log_aside_with_its_unit(tmp_path, restored):
    (tmp_path / "manifest.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / UNIT_CRYPTO_LOG).write_text("earlier run\n")
    stage = tmp_path.parent / f"{tmp_path.name}-stage"
    (stage / "configuration").mkdir(parents=True)
    layout.publish(stage, tmp_path, "overwrite")
    [aside] = (tmp_path / "superseded").iterdir()
    assert (aside / UNIT_CRYPTO_LOG).read_text() == "earlier run\n" and not (tmp_path / UNIT_CRYPTO_LOG).exists()


CHILD = ("import sys, pathlib; from cryptobench.shared.log.attach import LIBRARY_ROOT, attach, bind, command_run; "
         "from cryptobench.shared.log.crypto_log import process_log; folder = pathlib.Path(sys.argv[1]); folder.mkdir(parents=True, exist_ok=True); "
         "attach(LIBRARY_ROOT, ())\nwith command_run():\n    bind(folder); process_log.coded('plan_not_pulled: ' + folder.name)")


def child(folder, env):
    subprocess.run([sys.executable, "-c", CHILD, str(folder)], env={**os.environ, **env}, check=True, capture_output=True, text=True)


@pytest.mark.parametrize("bound", ["delta/results/dev-x", "app/checked"])
def test_a_joined_child_appends_to_its_parent_s_log_whatever_folder_it_binds(bound, tmp_path, restored):
    device = tmp_path / "device"
    device.mkdir()
    log_attach.attach(log_attach.LIBRARY_ROOT, (), kept=True)
    with log_attach.command_run():
        log_attach.bind(device)
        child(device / bound, log_attach.joining_env())
    lines = (device / KEPT_CRYPTO_LOG).read_text().splitlines()
    assert " started: " in lines[0] and lines[1].endswith(f"[notice] plan_not_pulled: {pathlib.Path(bound).name}") and " ended: " in lines[2]
    assert not list((device / pathlib.Path(bound).parts[0]).rglob("crypto.log"))


def test_a_stale_run_variable_is_ignored_and_the_child_writes_its_own_unit_log(tmp_path, restored):
    child(tmp_path / "unit", {log_attach.RUN_ENV: f"20261126T100000Z-bbbbbb 1 {tmp_path / 'parent.log'}"})
    lines = [line.split(" ", 1)[1] for line in (tmp_path / "unit" / UNIT_CRYPTO_LOG).read_text().splitlines()]
    assert lines[0].startswith("[info] run ") and lines[1].startswith(f"[debug] {log_attach.RUN_ENV} '20261126T100000Z-bbbbbb 1 ")
    assert lines[2] == "[notice] plan_not_pulled: unit" and not (tmp_path / "parent.log").exists()
