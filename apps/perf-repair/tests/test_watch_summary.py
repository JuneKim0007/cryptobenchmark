"""watch on a growing events.jsonl, and the summary's numbers on a scripted run."""
import io
import json
import re
import sys

import pytest

from helpers import QUIET
from testkit.flows.perf_repair.command import reported_run
from testkit.flows.perf_repair.model import label_charter
from testkit.flows.label_engine import LabelKind, billed
from testkit.fakes.clock import FakeClock

from cryptobench.shared.paths import RunTree
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.log.where import Where
from cryptobench.shared.log.event import DECISION, END, Event
from cryptobench.shared.log.emit import step
from perfrepair.log.__main__ import main as log_main
from cryptobench.shared.log.events_read import read_events
from perfrepair.log.summary import summarize
from perfrepair.log.progress import Progress
from perfrepair.log.watch import watch
from perfrepair.watch.__main__ import main as watch_main


def _scripted(tmp_path, limit=None):
    (tmp_path / "grouping").mkdir(parents=True, exist_ok=True)

    def body(_bind):
        with step("grouping", "build") as s:
            s.count(items=3)
        decide(LabelKind(), label_charter({"type": "object"}), billed(), tmp_path / "grouping", where=Where("grouping", "assign"), limit=limit,
               **QUIET)

    assert reported_run(tmp_path, body) == 0
    return [json.dumps(e.to_json()) for e in read_events(RunTree(tmp_path).log.events)]


def test_watch_follows_a_growing_file_and_stops_at_the_run_end(tmp_path):
    lines = _scripted(tmp_path / "source")
    path = RunTree(tmp_path).log.events
    path.parent.mkdir(parents=True)
    pending = list(lines)

    def grow(_):
        # half a line first: the follower reads it only once it is whole
        chunk = pending.pop(0) + "\n" if pending else ""
        with path.open("a") as f:
            f.write(chunk[:10])
        with path.open("a") as f:
            f.write(chunk[10:])

    out = io.StringIO()
    assert watch(path, False, out, sleep=grow, polls=100) == 0
    printed = out.getvalue().splitlines()
    counters = [p for p in printed if p.startswith("grouping assign ")]
    assert "0/3" in counters[0] and "3/3" in counters[-1] and "$0.0400" in counters[-1]
    assert ": ok (" in printed[-1] and not pending


def test_watch_from_start_replays_a_finished_run_and_exits(tmp_path, capsys):
    _scripted(tmp_path)
    assert watch_main([str(tmp_path), "--from-start", "--interval", "0"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "started" in out[0] and "ok" in out[-1]


def test_on_a_terminal_a_counter_rewrites_its_line(tmp_path):
    _scripted(tmp_path)
    out = io.StringIO()
    assert watch(RunTree(tmp_path).log.events, True, out, tty=True, sleep=lambda _: None, polls=2) == 0
    text = out.getvalue()
    assert "\rgrouping assign 1/3" in text


def scripted_runs(tmp_path, limits):
    for limit in limits:
        _scripted(tmp_path, limit=limit)
    return RunTree(tmp_path).log.events


def without(path, dropped):
    path.write_text("".join(line + "\n" for line in path.read_text().splitlines() if not dropped(line)))


def named(doc, events):
    """The summary's run ids as run1, run2.. in the order the runs started."""
    names = {run: f"run{n}" for n, run in enumerate(dict.fromkeys(e.run for e in events), 1)}
    return names, [names[r["run"]] for r in doc.get("runs", [])]


def fields(doc, events):
    grouping = doc["stages"]["grouping"]
    names, runs = named(doc, events)
    return {"run": names.get(doc["run"], doc["run"]), "outcome": doc["outcome"], "total": doc["total"]["modelCalls"],
            "totalCost": doc["total"]["costUsd"], "items": grouping["items"], "decisions": grouping["decisions"],
            "calls": grouping["modelCalls"], "rejections": grouping["rejections"], "tokens": grouping["tokens"],
            "cost": grouping["costUsd"], "problems": grouping["topProblems"], "buildRuns": grouping["steps"]["build"]["runs"],
            "slowest": sorted((s["item"], s["turns"]) for s in grouping["slowest"]), "runs": runs,
            "runOutcomes": [r["outcome"] for r in doc.get("runs", [])],
            "unsummed": doc["durationMs"] - sum(r["durationMs"] for r in doc.get("runs", [doc]))}


def no_end(line):
    return '"run_end"' in line


# id, the scripted runs' limits, a line filter dropped from events.jsonl, the narrowing -> the summary's fields
@pytest.mark.parametrize("limits, dropped, narrow, expected", [
    pytest.param((None,), None, {}, {
        "outcome": "ok", "total": 4, "items": 3, "decisions": {"decided": 3}, "calls": 4, "rejections": 1,
        "tokens": {"input": 400, "output": 40, "cacheRead": 200, "cacheWrite": 0}, "cost": 0.04,
        "problems": [{"problem": "label is empty", "count": 1}], "slowest": [("a", 2), ("b", 1), ("c", 1)], "buildRuns": 1},
        id="one-run-counts-calls-rejections-tokens-cost-problems"),
    pytest.param((1, None), None, {}, {
        "run": "all", "total": 4, "totalCost": 0.04, "items": 3, "runs": ["run1", "run2"], "unsummed": 0, "outcome": "ok 2"},
        id="every-run-unless-narrowed"),
    pytest.param((1, None), None, {"run": "run1"}, {"calls": 2}, id="narrowed-to-a-run"),
    pytest.param((1, None), None, {"last": True}, {"items": 2}, id="narrowed-to-the-last"),
    pytest.param((1, None), no_end, {}, {"runOutcomes": ["unfinished", "running"], "outcome": "running 1, unfinished 1"},
                 id="no-end-is-running-if-newest-else-unfinished"),
])
def test_summary(tmp_path, limits, dropped, narrow, expected):
    path = scripted_runs(tmp_path, limits)
    if dropped:
        without(path, dropped)
    events = read_events(path)
    if "run" in narrow:
        narrow = {"run": [r for r, n in named({}, events)[0].items() if n == narrow["run"]][0]}
    got = fields(summarize(events, **narrow), events)
    assert {k: got[k] for k in expected} == expected


def test_a_killed_model_step_still_counts_its_decisions_as_time(tmp_path, monkeypatch):
    clock = FakeClock(tick=0.002)
    monkeypatch.setattr(sys.modules[decide.__module__], "time", clock)
    monkeypatch.setattr(sys.modules[step.__module__], "time", clock)
    path = scripted_runs(tmp_path, (None,))
    without(path, lambda line: '"end"' in line and '"assign"' in line)
    events = read_events(path)
    dropped = sum(e.durationMs or 0 for e in events if e.event == DECISION and (e.stage, e.step) == ("grouping", "assign"))
    built = sum(e.durationMs or 0 for e in events if e.event == END and e.step == "build")
    assert dropped > 0 and summarize(events)["stages"]["grouping"]["durationMs"] == dropped + built


def report_only(tmp_path):
    def body(_bind):
        with step("report", "summary"):
            pass

    assert reported_run(tmp_path, body) == 0


def shown(out, err, events):
    names = named({}, events)[0] if events else {}
    doc = json.loads(out) if out.startswith("{") else None
    return {"json": names[doc["run"]] if doc else None, "named": sorted(n for r, n in names.items() if r in out),
            "costs": re.findall(r"\$\d+\.\d{4}", out)[:1], "err": err}


# id, the scripted runs' limits, a report-only run after them, the summary's flags -> exit and what it printed
@pytest.mark.parametrize("limits, report, flags, code, printed", [
    pytest.param((1, None), False, ["--json", "--last"], 0, {"json": "run2"}, id="json-of-the-last"),
    pytest.param((1, None), False, [], 0, {"named": ["run1", "run2"]}, id="text-names-every-run"),
    pytest.param((None,), True, [], 0, {"costs": ["$0.0400"]}, id="a-report-after-paid-runs-does-not-hide-them"),
    pytest.param((), False, [], 66, {"err": "error: missing_file: {tmp}/log/events.jsonl; no command has run on this device folder\n"},
                 id="no-events-is-one-error-line"),
])
def test_summary_command(tmp_path, capsys, limits, report, flags, code, printed):
    path = scripted_runs(tmp_path, limits)
    if report:
        report_only(tmp_path)
    capsys.readouterr()
    assert log_main(["summary", str(tmp_path), *flags]) == code
    out, err = capsys.readouterr()
    got = shown(out, err.replace(str(tmp_path), "{tmp}"), read_events(path) if limits else [])
    assert {k: got[k] for k in printed} == printed


def test_the_summary_ends_with_the_status_lines_of_the_runs_it_shows(tmp_path, capsys):
    events = read_events(scripted_runs(tmp_path, (1, None)))
    first, last = dict.fromkeys(e.run for e in events)
    assert summarize(events, last=True)["status"] == (RunTree(tmp_path).log.status).read_text().splitlines()[2:]
    assert log_main(["summary", str(tmp_path), "--last"]) == 0
    text = capsys.readouterr().out.splitlines()
    status = text[text.index("status:") + 1:]
    assert last in status[0] and last in status[-1] and not any(first in line for line in status)


def ev(event, kind="model", **kw):
    return Event("2026-11-03T00:00:00.000Z", "r", "grouping", "review", event, kind, **kw)


# id, the events fed in turn -> the lines the last one prints
@pytest.mark.parametrize("events, lines", [
    pytest.param([ev("start", data={"pending": 2}), ev("decision", outcome="reviewed"), ev("run_start", kind="static"),
                  ev("decision", outcome="reviewed")], ["grouping review 1/1 · 0 rejected · 0s"], id="a-run-start-drops-a-killed-counter"),
    pytest.param([Event("2026-11-03T00:00:00.000Z", "r", "run", "error", "error", "static", outcome="error", detail="missing_file: x")],
                 ["error: missing_file: x"], id="an-error-event-is-the-error-line"),
])
def test_progress(events, lines):
    progress = Progress()
    for e in events[:-1]:
        progress.feed(e)
    assert [line.text for line in progress.feed(events[-1])] == lines
