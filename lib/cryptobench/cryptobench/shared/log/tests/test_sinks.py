"""Where a logged line lands: the terminal (stdout or stderr, at the flag's threshold), crypto.log, events.jsonl and the run's problems."""
import logging
import re

import pytest

from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.emit import LOGGER, emit
from cryptobench.shared.log.levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO, CRYPTO_NOTICE, CRYPTO_WARN
from cryptobench.shared.log.problems import kept_in
from cryptobench.shared.log.stdout import RESULTS
from cryptobench.shared.paths import UNIT_CRYPTO_LOG
from testkit.logs import run_logged

ROOT = log_attach.LIBRARY_ROOT
pytestmark = pytest.mark.isolated_logging(ROOT, "perfrepair", "logtest")
ALWAYS = None
# each line a run of every form logs, with the lowest threshold that shows it (ALWAYS: a data line)
EVERY = [
    (CRYPTO_ERROR, "error: refused_plan: the failure"), (CRYPTO_WARN, "warning: output_kept: f: permission denied"),
    (CRYPTO_NOTICE, "notice: short_window: a: 1 s"), (CRYPTO_NOTICE, "notice: run_superseded: x moved"),
    (CRYPTO_DEBUG, "debug: worker_started: pipeline.py"), (CRYPTO_INFO, "an uncoded line"), (CRYPTO_DEBUG, "debug: an uncoded debug line"),
    (CRYPTO_INFO, "measure:   one process per case"), (CRYPTO_DEBUG, "debug: gate:      a poll"), (ALWAYS, "results:   /r"),
    (CRYPTO_NOTICE, "notice: reuse_refused: key differs"), (CRYPTO_INFO, "reused: probe.yaml"),
    (CRYPTO_NOTICE, "notice: at 25"), (CRYPTO_WARN, "warning: at 30"), (CRYPTO_ERROR, "error: at 40"),
]
FILE = ["[error] refused_plan: the failure", "[warn] output_kept: f: permission denied", "[notice] short_window: a: 1 s",
        "[notice] run_superseded: x moved", "[debug] worker_started: pipeline.py", "[info] an uncoded line", "[debug] an uncoded debug line",
        "[info] results:   /r", "[notice] reuse_refused: key differs", "[info] reused: probe.yaml", "[notice] at 25", "[warn] at 30",
        "[error] at 40"]
CODES = ["refused_plan", "output_kept", "short_window", "run_superseded", "worker_started", None, None, "results", "reuse_refused", "reused",
         None, None, None]
PROBLEMS = ["refused_plan: the failure", "output_kept: f: permission denied", "short_window: a: 1 s", "at 40"]
LINE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z \[(debug|info|notice|warn|error)\] .+")
RUN = re.compile(r".+ \[info\] run \S+ (started|ended): .+")


def every_form(_bind):
    process_log.crypto_log(CRYPTO_ERROR, "refused_plan", "the failure")
    process_log.coded("output_kept: f: permission denied")
    process_log.coded("short_window: a: 1 s")
    process_log.coded("run_superseded: x moved")
    process_log.crypto_log(None, "worker_started", "pipeline.py")
    process_log.crypto_log(CRYPTO_INFO, None, "an uncoded line")
    process_log.crypto_log(CRYPTO_DEBUG, None, "an uncoded debug line")
    process_log.progress("measure", "one process per case")
    process_log.progress("gate", "a poll", CRYPTO_DEBUG)
    process_log.data(RESULTS, "/r")
    process_log.adopt("warning: reuse_refused: key differs\nreused: probe.yaml\n")
    for level in (CRYPTO_NOTICE, CRYPTO_WARN, CRYPTO_ERROR):
        process_log.crypto_log(level, None, f"at {level}")


def flag_row(argv, threshold):
    shown = sorted(line for level, line in EVERY if level is ALWAYS or level >= threshold)
    return pytest.param(every_form, {"argv": argv}, {"shown": shown, "err": "error: refused_plan: the failure\nerror: at 40\n", "text": FILE,
                                                     "codes": CODES, "problems": PROBLEMS}, id="flag-" + ("-".join(argv) or "none"))


def bound_problems(_bind):
    with kept_in([]) as problems:
        process_log.coded("energy_failed: adb lost")
        process_log.coded("plan_not_pulled: adb lost")
    process_log.coded("energy_failed: after the block")
    assert problems == ["energy_failed: adb lost"]


def context_every_level(bind):
    process_log.crypto_log(CRYPTO_DEBUG, None, "before the folder")
    bind()
    process_log.derive(target="pixel").derive(suite="tiny").crypto_log(CRYPTO_WARN, "plan_not_pulled", "adb lost")
    assert log_attach.SINK.folder.joinpath(UNIT_CRYPTO_LOG).read_text().splitlines()[-1].endswith("[warn] plan_not_pulled: pixel tiny: adb lost")
    logging.getLogger(f"{ROOT}.x").info("a plain record")


def written_lines(run):
    lines = (run.folder / UNIT_CRYPTO_LOG).read_text().splitlines()
    return all(LINE.fullmatch(line) for line in lines) and RUN.fullmatch(lines[0]) and RUN.fullmatch(lines[-1]) \
        and lines[0].split()[3] == lines[-1].split()[3]


def each_level_with_context(_bind):
    process_log.crypto_log(CRYPTO_DEBUG, None, "a debug line")
    process_log.derive(target="t").crypto_log(CRYPTO_DEBUG, None, "with context")
    process_log.crypto_log(CRYPTO_INFO, None, "an info line")


def unwritable_bound_late(bind):
    process_log.crypto_log(CRYPTO_INFO, None, "buffered")
    bind()
    process_log.crypto_log(CRYPTO_WARN, "plan_not_pulled", "adb lost")
    process_log.crypto_log(CRYPTO_INFO, None, "after")


def dropped_then_unwritable(bind):
    for n in range(5):
        process_log.crypto_log(CRYPTO_DEBUG, None, f"before {n}")
    bind()
    process_log.crypto_log(CRYPTO_INFO, None, "after")


def hidden_lines(_bind):
    process_log.coded("run_superseded: x moved")
    process_log.coded("short_window: a: 1 s")
    process_log.progress("measure", "a progress line")
    process_log.coded("run_superseded: y moved")


def events_and_lines(_bind):
    emit("grouping", "build", "end", detail="not for the tty")
    logging.getLogger("logtest.inputs").info("for stdout")
    logging.getLogger("logtest.inputs").error("for stderr")


def closed_stdout(_bind):
    process_log.data(RESULTS, "/r")
    process_log.coded("run_superseded: x moved")
    process_log.crypto_log(CRYPTO_INFO, None, "after")


def run_lines_dropped(run):
    return [line for line in run.text if not line.startswith("[info] run ")]


UNWRITABLE_LINE = "warning: log_unwritable: {folder}/log/events.jsonl: Permission denied; the run goes on without its log files\n"

ROWS = [
    flag_row(("-q",), CRYPTO_ERROR), flag_row(("--log-level", "error"), CRYPTO_ERROR), flag_row(("--log-level", "warn"), CRYPTO_WARN),
    flag_row(("--log-level", "notice"), CRYPTO_NOTICE), flag_row((), CRYPTO_INFO), flag_row(("--log-level", "debug"), CRYPTO_DEBUG),
    flag_row(("-v",), CRYPTO_DEBUG),
    pytest.param(lambda _b: [process_log.crypto_log(None, code, detail) for code, detail in
                             (("refused_plan", "metrics [ALLOCATION]"), ("bundled_android_only", "x"), ("check_ok", "3 nodes"))], {},
                 {"out": "notice: bundled_android_only: x\ncheck_ok: 3 nodes\n", "err": "error: refused_plan: metrics [ALLOCATION]\n"},
                 id="kind-when-no-level"),
    pytest.param(lambda _b: process_log.crypto_log(None, "not_a_known_code", "x"), {}, {"raised": KeyError}, id="unknown-code-refused"),
    pytest.param(lambda _b: process_log.derive(target="pixel", suite="tiny").crypto_log(CRYPTO_WARN, "plan_not_pulled", "adb lost")
                 or process_log.derive(device="x"), {}, {"out": "warning: pixel tiny: plan_not_pulled: adb lost\n", "raised": ValueError},
                 id="subject-first"),
    pytest.param(lambda _b: [process_log.coded("temperature_unreadable: a: no skin sensor"), process_log.coded("not_supported: Cipher X"),
                             process_log.coded("prose a person should act on"), process_log.crypto_log(CRYPTO_ERROR, "refused_plan", "metrics")],
                 {}, {"out": "warning: temperature_unreadable: a: no skin sensor\nwarning: not_supported: Cipher X\n"
                             "warning: prose a person should act on\n", "err": "error: refused_plan: metrics\n"}, id="go-on-capped-at-warn"),
    pytest.param(bound_problems, {"argv": ("-q",), "problems": False}, {"out": "", "err": ""}, id="problems-bound-only-inside"),
    pytest.param(lambda _b: logging.getLogger(f"{ROOT}.somewhere").warning("plain") or process_log.crypto_log(CRYPTO_INFO, None, "a line"),
                 {}, {"out": "warning: plain\na line\n"}, id="plain-record-once"),
    pytest.param(events_and_lines, {"root": "logtest"}, {"out": "for stdout\n", "err": "error: for stderr\n"}, id="event-off-tty"),
    *[pytest.param(each_level_with_context, {"root": root}, {"out": "an info line\n", "check": lambda run: run_lines_dropped(run) == [
        "[debug] a debug line", "[debug] t: with context", "[info] an info line"]}, id=f"root-{root}") for root in (ROOT, "perfrepair")],
    pytest.param(context_every_level, {"argv": ("-q",), "bound": "by-script"},
                 {"out": "", "err": "", "check": lambda run: written_lines(run) and run.text[1:-1] == [
                     "[debug] before the folder", "[warn] plan_not_pulled: pixel tiny: adb lost", "[info] a plain record"]},
                 id="file-every-level-with-context"),
    pytest.param(closed_stdout, {"stdout": "closed"}, {"check": lambda run: run_lines_dropped(run) == [
        "[info] results:   /r", "[notice] run_superseded: x moved", "[info] after"]}, id="stdout-closed"),
    pytest.param(unwritable_bound_late, {"bound": "by-script", "unwritable": True},
                 {"out": "buffered\nwarning: plan_not_pulled: adb lost\nafter\n", "err": UNWRITABLE_LINE,
                  "check": lambda run: not (run.folder / "log").exists()}, id="unwritable-folder"),
    pytest.param(dropped_then_unwritable, {"bound": "by-script", "unwritable": True, "buffer_limit": 2},
                 {"out": "after\n", "err": UNWRITABLE_LINE}, id="unwritable-after-dropped"),
    pytest.param(hidden_lines, {"argv": ("-q",), "unwritable": True},
                 {"out": "", "err": UNWRITABLE_LINE + "notice: short_window: a: 1 s\n"}, id="unwritable-very-important-reaches-stderr"),
]


@pytest.mark.parametrize("script, knobs, expect", ROWS)
def test_line_reaches(script, knobs, expect, tmp_path):
    run = run_logged(tmp_path, script, **knobs)
    raised = expect.get("raised")
    assert type(run.raised) is raised if raised else run.raised is None, run.raised
    if "shown" in expect:
        assert sorted(run.out.splitlines() + run.err.splitlines()) == expect["shown"]
    for name in ("out", "err"):
        if name in expect:
            assert getattr(run, name) == expect[name].format(folder=tmp_path)
    if "text" in expect:
        assert [line for line in run.text if " run " not in line] == expect["text"]
    if "codes" in expect:
        assert [e["data"]["code"] for e in run.events if e["event"] == "log"] == expect["codes"]
    if "problems" in expect:
        assert run.problems == expect["problems"]
    assert expect.get("check", lambda _run: True)(run)
