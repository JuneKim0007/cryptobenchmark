"""A run's log files: events.jsonl's lines, records kept before the folder, a joined run, the early log of a failure that named no folder."""
import json
import logging
import os
import pathlib
import subprocess
import sys
from pathlib import Path

import pytest

from cryptobench.shared import paths
from cryptobench.shared.document.append import append_line
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.emit import LOGGER, emit, step
from cryptobench.shared.log.event import FIELDS, SCHEMA_VERSION, Event
from cryptobench.shared.paths import KEPT_CRYPTO_LOG, UNIT_CRYPTO_LOG
from cryptobench.shared.results import layout
from cryptobench.shared.stop.codes import CODES_LIST
from cryptobench.shared.stop.terminate import terminate
from testkit.logs import run_logged

ROOT, LIBRARY = "logtest", log_attach.LIBRARY_ROOT
pytestmark = pytest.mark.isolated_logging(ROOT, "runner", LIBRARY, LOGGER.name, clear=True)
WARN = next(c.code for c in CODES_LIST if c.action == "warn")
DIGEST = "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"


def ends(run):
    return [e for e in run.events if e["event"] == "end"]


def kept():
    root = paths.user_logs()
    return sorted(root.iterdir()) if root.is_dir() else []


def every_field(run):
    return [e["event"] for e in run.events] == ["run_start", "end", "run_end"] and len({e["run"] for e in run.events}) == 1 \
        and run.events[-1]["outcome"] == "ok" and all(set(e) == set(FIELDS) and e["schemaVersion"] == SCHEMA_VERSION
                                                      and Event.from_json(e).to_json() == e for e in run.events)


def before_the_folder(bind):
    bind()
    logging.getLogger(f"{ROOT}.inputs").info("after")


def counted_step(_bind):
    with step("grouping", "build") as s:
        log_attach.SINK.folder.joinpath("out.json").write_text("{}")
        s.count(items=4)
        s.wrote(log_attach.SINK.folder / "out.json")


def failing_step(_bind):
    with step("app", "detect"):
        raise ValueError("missing_file: x")


def nested(_bind):
    log_attach.attach(ROOT, ())
    with log_attach.command_run():
        emit("app", "detect", "end")


def step_and_terminate(_bind):
    with step("benchmark", "session") as s:
        s.count(cases=2)
    assert terminate(WARN, "d", stage="benchmark", step="session") == "warn"


def session_lines(_bind):
    from cryptobench.pipeline.orchestrator.run import Session
    Session(log_attach.SINK.folder, "s").log("worker_started: pipeline.py --bench", "host", "tier1")
    Session(log_attach.SINK.folder, "s").log("worker_ended: finished: results/dev-host/tier1", "host", "tier1")


def early_kept(run):
    [folder] = kept()
    text = (folder / UNIT_CRYPTO_LOG).read_text()
    return "device_lost: before any folder" in text and f"early_log: no results folder was named; this run's log is in {folder}" in text \
        and "early_log" not in run.out


def raising(error):
    def script(_bind):
        process_log.coded("device_lost: before any folder")
        raise error
    return script


def dropped(bind):
    for n in range(5):
        emit("x", f"s{n}", "end")
    bind()


BEFORE_FOLDER = lambda _bind: process_log.coded("device_lost: before any folder")
EARLY = {"root": LIBRARY, "bound": "never", "outcome": "failed"}

ROWS = [
    pytest.param(lambda _b: emit("grouping", "build", "end", outcome="ok", durationMs=3, data={"counts": {"items": 2}}), {}, every_field,
                 id="every-field-of-the-schema"),
    pytest.param(before_the_folder, {"bound": "by-script", "before": lambda: logging.getLogger(f"{ROOT}.config.load").debug("setting a: 1 (default)")}, lambda run: [e["detail"] for e in run.events if e["event"] == "log"] == [
        "setting a: 1 (default)", "after"] and run.events[0]["event"] == "run_start" and run.events[1]["outcome"] == "debug"
        and run.events[1]["stage"] == "config", id="before-the-folder-kept-in-order"),
    pytest.param(lambda _b: emit("x", "y", "end"), {"folder": "absent"}, lambda run: not run.folder.exists(), id="missing-folder-never-created"),
    pytest.param(counted_step, {}, lambda run: ends(run)[0]["outcome"] == "ok" and ends(run)[0]["durationMs"] >= 0 and ends(run)[0]["data"] == {
        "counts": {"items": 4}, "files": {"out.json": DIGEST}}, id="step-counts-and-digests"),
    pytest.param(failing_step, {"raised": ValueError}, lambda run: ends(run)[0]["outcome"] == "failed" and "missing_file" in ends(run)[0]["detail"]
                 and run.events[-1]["outcome"] == "failed", id="failing-step-ends-failed"),
    pytest.param(nested, {}, lambda run: [e["event"] for e in run.events] == ["run_start", "end", "run_end"]
                 and len({e["run"] for e in run.events}) == 1, id="called-command-joins-the-run"),
    pytest.param(dropped, {"bound": "by-script", "buffer_limit": 3},
                 lambda run: [e["data"]["dropped"] for e in run.events if e["data"].get("code") == "log_dropped"] == [3]
                 and [e["step"] for e in ends(run)] == ["s0", "s1"], id="records-past-the-buffer-counted"),
    pytest.param(lambda _b: emit("x", "y", "end", data={"files": ["a"], "when": object()}), {},
                 lambda run: ends(run)[0]["data"]["files"] == ["a"] and ends(run)[0]["data"]["when"].startswith("<object object"),
                 id="odd-data-kept"),
    pytest.param(lambda _b: emit("x", "z", "end"), {"views": (("ends.log", lambda e: e.step if e.event == "end" else None),)},
                 lambda run: (run.folder / "ends.log").read_text() == "z\n", id="view-appends-beside-events"),
    pytest.param(step_and_terminate, {"root": "runner"}, lambda run: [(e["step"], e["event"]) for e in run.events[1:-1]] == [
        ("session", "start"), ("session", "end"), ("session", "finding")] and run.events[2]["data"] == {"counts": {"cases": 2}}
        and run.events[3]["data"]["code"] == WARN and len({e["run"] for e in run.events}) == 1 and run.events[0]["event"] == "run_start"
        and run.events[-1]["outcome"] == "ok", id="terminate-writes-its-finding"),
    pytest.param(lambda _b: layout.announce(log_attach.SINK.folder) or process_log.coded("plan_not_pulled: adb lost"),
                 {"root": LIBRARY, "env": {log_attach.RUN_ENV: f"20260101T000000Z-abcdef {os.getppid()} "}},
                 lambda run: [(e["event"], e["run"]) for e in run.events] == [("log", "20260101T000000Z-abcdef")] * 2, id="parent-named-run-joined"),
    pytest.param(session_lines, {"root": LIBRARY}, lambda run: {"[debug] worker_started: host tier1: pipeline.py --bench",
                                                                "[debug] worker_ended: host tier1: finished: results/dev-host/tier1"} <= set(run.text),
                 id="session-debug-lines"),
    pytest.param(BEFORE_FOLDER, EARLY, early_kept, id="early-failure-kept-in-user-logs"),
    *[pytest.param(raising(error), {**EARLY, "raised": SystemExit}, lambda run, n=folders: len(kept()) == n, id=name)
      for error, folders, name in ((SystemExit(69), 1, "early-fail-exit"), (SystemExit(2), 0, "early-usage"), (SystemExit(0), 0, "early-exit-0"),
                                   (SystemExit(None), 0, "early-bare-exit"))],
    pytest.param(BEFORE_FOLDER, {**EARLY, "outcome": "ok"}, lambda run: kept() == [], id="early-finished-keeps-none"),
    pytest.param(BEFORE_FOLDER, {**EARLY, "user_logs": "under-a-file"}, lambda run: run.err.startswith("warning: log_unwritable: "),
                 id="early-folder-unwritable"),
]


@pytest.mark.parametrize("script, knobs, check", ROWS)
def test_run_log(script, knobs, check, tmp_path, monkeypatch):
    knobs = {"root": ROOT, **knobs}
    raised = knobs.pop("raised", None)
    folder = tmp_path / "absent" if knobs.pop("folder", None) == "absent" else tmp_path
    if knobs.pop("user_logs", None):
        (tmp_path / "file").write_text("")
        monkeypatch.setattr(log_attach, "user_logs", lambda: tmp_path / "file" / "logs")
    run = run_logged(folder, script, **knobs)
    assert type(run.raised) is raised if raised else run.raised is None, run.raised
    assert check(run)


@pytest.mark.parametrize("platform, folder", [("linux", "{XDG_STATE_HOME}/cryptobench/log"), ("darwin", "{HOME}/Library/Logs/cryptobench")])
def test_user_logs(platform, folder, monkeypatch):
    monkeypatch.setattr("sys.platform", platform)
    assert paths.user_logs() == Path(folder.format(**os.environ))


def test_append_line_after_a_cut_line_writes_a_newline_first(tmp_path):
    path, cut = tmp_path / "a.jsonl", '{"schemaVersion": 1, "ts": "2026'
    path.write_text('{"n": 1}\n' + cut)
    assert append_line(path, json.dumps({"n": 2})) and not append_line(path, json.dumps({"n": 3}))
    assert path.read_text() == '{"n": 1}\n' + cut + '\n{"n": 2}\n{"n": 3}\n'


CHILD = ("import sys, pathlib; from cryptobench.shared.log.attach import LIBRARY_ROOT, attach, bind, command_run; "
         "from cryptobench.shared.log.crypto_log import process_log; folder = pathlib.Path(sys.argv[1]); folder.mkdir(parents=True, exist_ok=True); "
         "attach(LIBRARY_ROOT, ())\nwith command_run():\n    bind(folder); process_log.coded('plan_not_pulled: ' + folder.name)")


@pytest.mark.process
@pytest.mark.parametrize("bound, joined", [("delta/results/dev-x", True), ("app/checked", True), ("unit", False)],
                         ids=["joined-delta", "joined-app", "stale-variable-own-log"])
def test_child_log(bound, joined, tmp_path):
    device = tmp_path / "device"
    device.mkdir()
    log_attach.attach(LIBRARY, (), kept=True)
    with log_attach.command_run():
        log_attach.bind(device)
        stale = {log_attach.RUN_ENV: f"20261126T100000Z-bbbbbb 1 {tmp_path / 'parent.log'}"}
        subprocess.run([sys.executable, "-c", CHILD, str(device / bound)], env={**os.environ, **(log_attach.joining_env() if joined else stale)},
                       check=True, capture_output=True, text=True)
    if joined:
        lines = (device / KEPT_CRYPTO_LOG).read_text().splitlines()
        assert " started: " in lines[0] and lines[1].endswith(f"[notice] plan_not_pulled: {pathlib.Path(bound).name}") and " ended: " in lines[2]
        assert not list((device / pathlib.Path(bound).parts[0]).rglob("crypto.log"))
    else:
        lines = [line.split(" ", 1)[1] for line in (device / bound / UNIT_CRYPTO_LOG).read_text().splitlines()]
        assert lines[0].startswith("[info] run ") and lines[1].startswith(f"[debug] {log_attach.RUN_ENV} '20261126T100000Z-bbbbbb 1 ")
        assert lines[2] == "[notice] plan_not_pulled: unit" and not (tmp_path / "parent.log").exists()
