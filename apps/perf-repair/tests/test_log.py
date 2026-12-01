"""log/: perf-repair's views derived from the events they were written from, coded errors and bug.log."""
import json

import pytest

from cryptobench.shared.paths import RunTree
from cryptobench.shared.paths import AI_LOGS
from perfrepair import failure
from perfrepair.log import attach
from cryptobench.shared.log.emit import emit
from perfrepair.log.read import read_events
from perfrepair.log.views import render


def _run(folder, body):
    attach()
    return failure.reported(lambda: (attach(folder), body())[1])


def _lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def _model_turns(tmp_path):
    def body():
        emit("grouping", "assign", "decision", kind="model", item="i1", outcome="dropped", durationMs=1200,
             tokens={"input": 10, "output": 2}, costUsd=0.001, ref="log/ai/grouping.yaml#1",
             data={"calls": 1, "rejected": 1, "problems": ["gate: no such group"]})
        emit("grouping", "build", "end", outcome="ok")
    _run(tmp_path, body)


def test_each_view_is_the_render_of_the_events_it_was_written_from(tmp_path, logger):
    _model_turns(tmp_path)
    events = read_events(RunTree(tmp_path).log.events)
    for name, lines in render(events).items():
        path = tmp_path / name
        assert (path.read_text() if path.exists() else "") == "".join(line + "\n" for line in lines)
    # the attempt log is the AI view: no view of events copies it
    assert not (tmp_path / AI_LOGS).exists() and not (tmp_path / "log/grouping").exists()


def coded():
    raise ValueError("missing_file: x")


def uncoded():
    raise KeyError("oops")


def failed(tmp_path, body, folder, capsys):
    """The exit, stderr's first two lines ({tmp} for the folder), the events (event, outcome) and bug.log's traceback head and tail."""
    if folder:
        code = _run(tmp_path, body)
    else:
        attach()
        code = failure.reported(body)
    err = capsys.readouterr().err.replace(str(tmp_path), "{tmp}").splitlines()[:2]
    log = RunTree(tmp_path).log
    events = [(e["event"], e.get("outcome")) for e in _lines(log.events)] if log.events.exists() else None
    bug = log.bug.read_text().splitlines() if log.bug.exists() else None
    return code, err, events, bug and (bug[1], bug[-1])


# id, the command's body, whether it names its folder -> exit, stderr, events, bug.log
@pytest.mark.parametrize("body, folder, outcome", [
    pytest.param(coded, True, (66, ["error: missing_file: x"], [("run_start", None), ("error", "error"), ("run_end", "failed")], None),
                 id="a-coded-error-is-no-bug"),
    pytest.param(uncoded, True, (70, ["error: bug: KeyError: 'oops'; traceback in {tmp}/log/bug.log"],
                                 [("run_start", None), ("bug", "error"), ("run_end", "bug")],
                                 ("Traceback (most recent call last):", "KeyError: 'oops'")),
                 id="an-uncoded-exception-is-one-line-and-its-traceback-in-bug-log"),
    pytest.param(lambda: {}["x"], False, (70, ["error: bug: KeyError: 'x'", "Traceback (most recent call last):"], None, None),
                 id="a-bug-before-the-folder-is-known-prints-its-traceback"),
])
def test_failure(tmp_path, logger, capsys, body, folder, outcome):
    assert failed(tmp_path, body, folder, capsys) == outcome
