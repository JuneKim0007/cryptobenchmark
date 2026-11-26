"""pipeline.py's log: a run's records reach crypto.log and events.jsonl beside its manifest, its failure line among them; the tty level is a flag."""
import json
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
from cryptobench.shared.log.warn import warn
from cryptobench.shared.paths import CRYPTO_LOG, RunTree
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


def test_a_failed_run_logs_its_warning_and_its_error_line_beside_its_folder(tmp_path, monkeypatch, capsys, restored):
    def main():
        warn("plan_not_pulled: adb lost")
        layout.announce(tmp_path)
        raise CommandError("refused_plan: metrics [ALLOCATION]")

    monkeypatch.setattr(pipeline, "main", main)
    with pytest.raises(SystemExit):
        pipeline.logged()
    assert capsys.readouterr() == (f"warning: plan_not_pulled: adb lost\nresults:   {tmp_path}\n", "error: refused_plan: metrics [ALLOCATION]\n")
    lines = [line.split(" ", 1)[1] for line in (tmp_path / CRYPTO_LOG).read_text().splitlines()]
    assert re.fullmatch(r"\[info\] run \S+ started: .+", lines[0]) and lines[1:3] == ["[warn] plan_not_pulled: adb lost",
                                                                                            "[error] refused_plan: metrics [ALLOCATION]"]
    assert re.fullmatch(r"\[info\] run \S+ ended: failed in \d+\.\ds", lines[3]) and len(lines) == 4
    events = [json.loads(line) for line in RunTree(tmp_path).log.events.read_text().splitlines()]
    assert [e["event"] for e in events] == ["run_start", "log", "log", "run_end"] and events[-1]["outcome"] == "failed"


def test_a_run_whose_parent_names_its_run_joins_it(tmp_path, monkeypatch, restored):
    monkeypatch.setenv(log_attach.RUN_ENV, "20260101T000000Z-abcdef")
    monkeypatch.setattr(pipeline, "main", lambda: layout.announce(tmp_path) or warn("plan_not_pulled: adb lost"))
    pipeline.logged()
    events = [json.loads(line) for line in RunTree(tmp_path).log.events.read_text().splitlines()]
    assert [(e["event"], e["run"]) for e in events] == [("log", "20260101T000000Z-abcdef")]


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
        Session(tmp_path, "s").log("start: pipeline.py --bench", "host", "tier1")
        Session(tmp_path, "s").log("finished: results/dev-host/tier1", "host", "tier1")

    monkeypatch.setattr(pipeline, "main", main)
    pipeline.logged()
    lines = [line.split(" ", 1)[1] for line in (tmp_path / CRYPTO_LOG).read_text().splitlines()]
    assert "[debug] host tier1: start: pipeline.py --bench" in lines and "[debug] host tier1: finished: results/dev-host/tier1" in lines


def test_a_rerun_moves_the_earlier_crypto_log_aside_with_its_unit(tmp_path, restored):
    (tmp_path / "manifest.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / CRYPTO_LOG).write_text("earlier run\n")
    stage = tmp_path.parent / f"{tmp_path.name}-stage"
    (stage / "configuration").mkdir(parents=True)
    layout.publish(stage, tmp_path, "overwrite")
    [aside] = (tmp_path / "superseded").iterdir()
    assert (aside / CRYPTO_LOG).read_text() == "earlier run\n" and not (tmp_path / CRYPTO_LOG).exists()


def test_a_joined_run_s_open_crypto_log_stays_and_an_earlier_closed_one_moves(tmp_path, monkeypatch, restored):
    earlier = "2026-11-26T09:00:00.000Z [info] run 20261126T090000Z-aaaaaa started: guide\n" \
              "2026-11-26T09:00:01.000Z [info] run 20261126T090000Z-aaaaaa ended: ok in 1.0s\n"
    joined = "2026-11-26T10:00:00.000Z [info] run 20261126T100000Z-bbbbbb started: guide\n"

    def rerun(log):
        (tmp_path / "manifest.yaml").write_text("schemaVersion: 1\n")
        (tmp_path / CRYPTO_LOG).write_text(log)
        stage = tmp_path.parent / f"{tmp_path.name}-stage"
        (stage / "configuration").mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(pipeline, "main", lambda: layout.publish(stage, tmp_path, "overwrite"))
        pipeline.logged()
        return sorted((tmp_path / "superseded").iterdir())[-1]

    monkeypatch.setenv(log_attach.RUN_ENV, "20261126T100000Z-bbbbbb")
    aside = rerun(earlier + joined)
    assert (tmp_path / CRYPTO_LOG).read_text() == earlier + joined and not (aside / CRYPTO_LOG).exists()
    aside = rerun(earlier)
    assert (aside / CRYPTO_LOG).read_text() == earlier and not (tmp_path / CRYPTO_LOG).exists()
