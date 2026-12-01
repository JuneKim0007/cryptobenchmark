"""log/status.py: the status view, a line per outcome keyed by its code word; one fake guide run end to end."""

import pytest
from testkit.flows.perf_repair.guide import guide_from_root

from cryptobench.shared.paths import RunTree
from cryptobench.shared.paths import PIPELINE_LOGS, STATUS_LOG
from perfrepair import failure
from perfrepair.app.facts.path_id import path_id
from cryptobench.shared.log.event import BUG, END, ERROR, FINDING, RUN_END, RUN_START, Event
from perfrepair.log import attach
from perfrepair.log.read import read_events
from perfrepair.log.status import code_in_line, status_line
from perfrepair.log.views import render


def ev(stage, step, event, **kw):
    return Event("2026-11-03T00:00:00.000Z", "r1", stage, step, event, **kw)


@pytest.mark.parametrize("text,code", [
    ("no_options: none of 3 scopes", "no_options"), ("missing_device_stage at grouping", "missing_device_stage"),
    ("bug: x", "bug"), ("pipeline exited 1 (device)", "fallback"), ("none of 46 scopes", "fallback"), ("", "fallback")])
def test_a_code_is_an_underscored_word_or_a_word_before_a_colon(text, code):
    assert code_in_line(text, "fallback") == code


REPORTED = {"code": "pipeline_failed", "reported": True}

# id, the event -> its status line (None: no line of its own)
LINES = [
    ("a-run-start", ev("run", "guide", RUN_START, detail="guide --device"), "run r1 2026-11-03T00:00:00.000Z: guide --device"),
    ("an-app-stop", ev("guide", "target", END, app="a", outcome="stop", detail="no_options at dossier: none of 2 scopes has an option",
                       data={"code": "no_options", "step": "dossier"}), "no_options app a at dossier: none of 2 scopes has an option"),
    ("an-app-reused", ev("guide", "target", END, app="b", outcome="reused"), "reused app b"),
    ("a-step-stop", ev("guide", "grouping", END, outcome="stop", detail="missing_device_stage: 2 of 2 items have no decision"), "missing_device_stage guide grouping: 2 of 2 items have no decision"),
    ("an-app-step-stop-has-no-line-the-target-line-says-it", ev("guide", "dossier", END, app="a", outcome="stop", detail="no_options: per app, the target line says it"),
     None),
    ("a-device-step-ran", ev("device", "probe", END, outcome="ran", detail="no manifest.yaml"), "ran device probe: no manifest.yaml"),
    ("a-device-step-failed", ev("device", "benchmark", END, outcome="failed", detail="BenchmarkRunError: pipeline exited 1 (device); last lines:\n"
                                                                              "warning: w\nerror: crashed\nmore"), "failed device benchmark: BenchmarkRunError: pipeline exited 1 (device); last error: crashed"),
    ("a-device-step-ok-has-no-line", ev("device", "selection", END, outcome="ok"), None),
    ("an-error", ev("run", "error", ERROR, outcome="error", detail="missing_file: x.json"), "missing_file error: x.json"),
    ("a-bug", ev("run", "bug", BUG, outcome="bug", detail="KeyError: 'k'"), "bug run bug: KeyError: 'k'"),
    ("a-run-end", ev("run", "guide", RUN_END, outcome="exit 1", durationMs=1500), "end r1: exit 1 (1.5s)"),
    ("a-device-end-terminate-reported", ev("device", "probe", END, outcome="failed", detail="Halt: pipeline_failed: x", data=REPORTED), None),
    ("a-guide-end-terminate-reported", ev("guide", "prerequisites", END, outcome="stop", detail="pipeline_failed: x", data=REPORTED), None),
    ("an-app-end-terminate-reported", ev("guide", "target", END, app="a", outcome="stop", detail="pipeline_failed: x", data=REPORTED), None),
    ("a-finding-names-its-code-item-and-where-to-look", ev("device", "pipeline", FINDING, item="device", outcome="pipeline_failed",
                                                           detail="exit 3; error: x", ref="log/pipeline/r1.log"), "pipeline_failed device: exit 3; error: x; see log/pipeline/r1.log"),
    ("a-finding-of-a-metric", ev("device", "measures", FINDING, item="energyJ", outcome="perf_mode_unmeasured",
                                 detail="perf_mode_unmeasured: energyJ is selected but c.yaml does not set it"), "perf_mode_unmeasured energyJ: energyJ is selected but c.yaml does not set it"),
]


@pytest.mark.parametrize("event, line", [pytest.param(*row[1:], id=row[0]) for row in LINES])
def test_status_line(event, line):
    assert status_line(event) == line


def test_a_guide_run_renders_exactly_its_outcomes(base, logger, monkeypatch):
    a, b = base.app("a"), base.app("b")
    monkeypatch.setenv("FAKE_FAIL_APP", path_id(b))
    attach()
    assert failure.reported(lambda: (attach(base.run_dir), base.go([a, b], device=True)[0])[1]) == 1
    status = (RunTree(base.run_dir).log.status).read_text().splitlines()
    assert status == render(read_events(RunTree(base.run_dir).log.events))[STATUS_LOG]
    last = status[max(n for n, line in enumerate(status) if line.startswith("run ")):]
    pa, pb = path_id(a), path_id(b)
    assert ": exit 1 (" in last[-1]
    words = {line.split()[0] for line in last}
    assert {"interop_unverified", "not_on_device", "ok", "pipeline_failed"} <= words
    failed = next(line for line in last if line.startswith("pipeline_failed "))
    assert f"app {pb}" in failed and f"ok app {pa}" in last
    # the failure line points at the transcript line where its device run starts
    transcript, at = failed.split("see ")[1].split(";")[0].rsplit(":", 1)
    assert (base.run_dir / transcript).read_text().splitlines()[int(at) - 1] == f"# device app {pb}"


def test_a_first_run_whose_pipeline_fails_still_reports_it_in_the_device_folder(tmp_path, capsys, logger, monkeypatch):
    monkeypatch.setenv("FAKE_INTERRUPT", "1")
    code, _ = guide_from_root(tmp_path)
    device = tmp_path / "results" / "fake-api36-00000000"
    status = (RunTree(device).log.status).read_text().splitlines()
    assert code == 1 and not (RunTree(device).manifest).exists()
    # one line for the failure: no `failed device probe`, no `prerequisites_failed` after it
    assert [line.split()[0] for line in status] == ["run", "pipeline_failed", "end"]
    assert (device / f"{PIPELINE_LOGS}/{status[0].split()[1]}.log").is_file()
