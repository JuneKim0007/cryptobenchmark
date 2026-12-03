"""How each command that opens a run ends it: pipeline.py, facade.py and a perf-repair command on the same endings. A row gives the exit,
run_end's outcome, the events between run_start and run_end, and stderr (each traceback's head, then the last line)."""
import runpy
import signal
import subprocess
import sys
from types import SimpleNamespace

import pytest

import facade  # noqa: F401  puts the benchmark runner and perfrepair on the path
import explain
import failure
import pipeline
from cryptobench.shared import paths
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.stop import interrupt
from cryptobench.shared.stop.interrupt import Interrupted
from cryptobench.shared.stop.terminate import terminate
from facade import check, phases, tree
from perfrepair.failure import last_failure, reported
from perfrepair.log import __main__ as perf_log, attach
from perfrepair.watch import __main__ as watch
from testkit.capture import exit_of
from testkit.logs import Logged, bound_step

PIPELINE, STACKTRACE, FACADE, PERF_REPAIR = "pipeline", "pipeline-stacktrace", "facade", "perf-repair"
pytestmark = pytest.mark.isolated_logging(log_attach.LIBRARY_ROOT, "perfrepair")
HALTED = "error: perf_mode_unmeasured: energy"
STOPPED = f"error: interrupted: stopped by SIGTERM; next: {codes()['interrupted']['next']}"
TRACE = "Traceback (most recent call last):"


def run_pipeline(step, patch, flags=()):
    patch.setattr(pipeline, "main", step)
    patch.setattr(sys, "argv", ["pipeline.py", *flags])
    return exit_of(pipeline.logged)


def run_facade(step, patch):
    patch.setattr(check, "check", lambda _settings: SimpleNamespace(problems=[], nodes=[], index=None))
    patch.setattr(tree, "lines", lambda _nodes: [])
    patch.setattr(tree, "document", lambda _nodes: {})
    patch.setattr(phases, "run_phases", lambda *_: step())
    patch.setattr(interrupt, "stop_like_ctrl_c", lambda: None)
    patch.setattr(sys, "argv", ["facade.py", "--settings", "s.yaml"])
    return exit_of(runpy.run_path, str(paths.code_root() / "apps/cli/facade.py"), run_name="__main__")


def run_perf_repair(step, patch):
    attach()
    return exit_of(lambda: sys.exit(reported(step)))


RUNS = {PIPELINE: run_pipeline, FACADE: run_facade, PERF_REPAIR: run_perf_repair,
        STACKTRACE: lambda step, patch: run_pipeline(step, patch, ("--stacktrace",))}


class Unprintable(Exception):
    def __str__(self):
        raise RuntimeError("no words")


def raising(error):
    def script(_bind):
        raise error
    return script


def halting(_bind):
    terminate("perf_mode_unmeasured", "energy", stage="device", step="s")


def returning(value):
    return lambda _bind: value


OK, CODED, BUG = returning(0), raising(CommandError("refused_plan: x")), raising(KeyError("k"))
KEY = "error: bug: KeyError: 'k'"
TRACED = [KEY, TRACE, "KeyError: 'k'"]
LINE = "error: refused_plan: x"
CHILD = "error: subprocess_failed: x exited 3"
UNWRITTEN = "warning: log_unwritable: {folder}/log/events.jsonl: Permission denied; the run goes on without its log files"
UNBOUND, UNWRITABLE = {"bound": "never"}, {"unwritable": True}
HALT = [("finding", "perf_mode_unmeasured"), ("log", "perf_mode_unmeasured")]
# the facade's own record before its phases
CHECKED = "check_ok"
COMMANDS = (PIPELINE, FACADE, PERF_REPAIR)


def run_ended(command, script, folder, patch, capsys, bound):
    """The exit (what escaped instead, by type), run_end's outcome, the events between and stderr."""
    step = bound_step(script, lambda: attach(folder) if command == PERF_REPAIR else log_attach.bind(folder), bound)
    try:
        code = RUNS[command](step, patch)
    except BaseException as error:
        code = type(error).__name__
    last_failure()
    err = capsys.readouterr().err.replace(str(folder), "{folder}").splitlines()
    if TRACE in err:
        at = err.index(TRACE)
        err = [*err[:at], *[TRACE] * err.count(TRACE), err[-1]]
    events = Logged("", "", folder, None, None).events
    return code, events[-1]["outcome"] if events else None, \
        [(e["event"], e["data"].get("code")) for e in events[1:-1] if e["data"].get("code") != CHECKED], err


def alike(*left, commands=COMMANDS):
    return dict.fromkeys(commands, left)


# id, the command's step, the knobs, and per command what it leaves
ENDINGS = [
    ("ok", returning(0), {}, alike(0, "ok", [], [])),
    ("a-step-that-returns-nothing", returning(None), {}, alike(0, "ok", [], [], commands=(PIPELINE, PERF_REPAIR))),
    ("a-step-s-own-exit", returning(3), {}, alike(3, "exit 3", [], [], commands=(FACADE, PERF_REPAIR))),
    ("a-route-s-return-is-no-exit", returning(3), {}, alike(0, "ok", [], [], commands=(PIPELINE,))),
    ("coded", CODED, {}, {
        PIPELINE: (1, "failed", [("log", "refused_plan")], [LINE]),
        FACADE: (1, "failed", [("log", "refused_plan")], [LINE]),
        PERF_REPAIR: (1, "failed", [("error", "refused_plan")], [LINE])}),
    ("halt", halting, {}, {
        PIPELINE: (1, "failed", HALT, [HALTED]),
        FACADE: (1, "failed", HALT, [HALTED]),
        PERF_REPAIR: (1, "failed", HALT, [HALTED])}),
    ("a-failed-child", raising(subprocess.CalledProcessError(3, ["x"])), {}, {
        PIPELINE: (1, "failed", [("log", "subprocess_failed")], [CHILD]),
        FACADE: (1, "failed", [("log", "subprocess_failed")], [CHILD]),
        PERF_REPAIR: (1, "failed", [("error", "subprocess_failed")], [CHILD])}),
    ("bug", BUG, {}, {
        PIPELINE: (70, "bug", [("bug", "bug")], [KEY]),
        STACKTRACE: (70, "bug", [("bug", "bug")], TRACED),
        FACADE: (70, "bug", [("bug", "bug")], TRACED),
        PERF_REPAIR: (70, "bug", [("bug", "bug")], [f"{KEY}; traceback in {{folder}}/log/bug.log"])}),
    ("bug-with-no-folder", BUG, UNBOUND, {
        PIPELINE: (70, None, [], [KEY]), **alike(70, None, [], TRACED, commands=(FACADE, PERF_REPAIR))}),
    ("interrupt", raising(Interrupted(signal.SIGTERM)), {}, {
        PIPELINE: (143, "interrupted", [("log", "interrupted")], [STOPPED]),
        FACADE: (143, "interrupted", [("log", "interrupted")], [STOPPED]),
        PERF_REPAIR: (143, "interrupted", [("log", "interrupted")], [STOPPED])}),
    ("a-parser-s-exit", raising(SystemExit(2)), {}, alike(2, "failed", [], [])),
    ("a-reported-failure-s-exit", raising(SystemExit(69)), {}, alike(69, "failed", [], [])),
    ("an-exit-0", raising(SystemExit(0)), {}, alike(0, "ok", [], [])),
    ("a-failure-while-ending", raising(Unprintable()), {}, alike("RuntimeError", "failed", [], [])),
    ("an-unwritable-log-folder", CODED, UNWRITABLE, alike(1, None, [], [UNWRITTEN, LINE])),
    ("a-nested-coded-failure-is-the-caller-s-to-record", lambda _bind: reported(lambda: CODED(None)), {},
     {PERF_REPAIR: (1, "exit 1", [("log", "refused_plan")], [LINE])}),
    ("a-nested-bug-is-the-outermost-s-one-traceback", lambda _bind: reported(lambda: BUG(None)), UNBOUND,
     {PERF_REPAIR: (70, None, [], TRACED)}),
    ("a-nested-interrupt-is-the-outermost-s-one-line", lambda _bind: reported(lambda: raising(Interrupted(signal.SIGTERM))(None)), {},
     {PERF_REPAIR: (143, "interrupted", [("log", "interrupted")], [STOPPED])}),
]
ROWS = [pytest.param(command, script, knobs, left, id=f"{name}-{command}") for name, script, knobs, value in ENDINGS for command, left in value.items()]


@pytest.mark.parametrize("command, script, knobs, value", ROWS)
def test_run_end(command, script, knobs, value, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "device"
    folder.mkdir()
    if knobs == UNWRITABLE:
        folder.chmod(0o500)
    try:
        assert run_ended(command, script, folder, monkeypatch, capsys, knobs.get("bound", "first")) == value
    finally:
        folder.chmod(0o700)


def watching(patch, error):
    if error:
        patch.setattr(watch, "watch", lambda *_: raising(error)(None))
    return lambda folder: watch.main([str(folder), "--from-start", "--interval", "0"])


def torn_events(folder):
    log = paths.RunTree(folder).log.events
    log.parent.mkdir()
    log.write_text("no json\n")


def bootstrap(error):
    def end(_folder):
        with failure.reported():
            raise error
    return end


def explaining(folder):
    (folder / "dev").mkdir()
    (folder / "dev/manifest.yaml").write_text("{}")
    sys.argv = ["explain.py", "--results", str(folder), "--device-id", "dev"]
    with failure.reported():
        explain.main()


TORN = "error: events_unreadable: line 1: Expecting value: line 1 column 1 (char 0)\n"

# id, the folder's change, the command (given monkeypatch) on the folder -> its exit, stdout and stderr; none opens a run
NO_RUN = [
    ("watch-interrupted", None, lambda patch: watching(patch, KeyboardInterrupt()), (130, "\n", "")),
    ("watch-unreadable-events", torn_events, lambda patch: watching(patch, None), (1, "", TORN)),
    ("log-unreadable-events", torn_events, lambda _patch: lambda folder: perf_log.main(["summary", str(folder)]), (1, "", TORN)),
    ("bootstrap-command-error", None, lambda _patch: bootstrap(CommandError("refused_plan: x")), (1, "", LINE + "\n")),
    ("bootstrap-any-other-error-escapes", None, lambda _patch: bootstrap(InputError("missing_file: x")), ("InputError", "", "")),
    ("explain-without-a-configuration", None, lambda _patch: explaining, (66, "", "error: missing_file: {folder}/dev/configuration/effective.yaml\n")),
]


@pytest.mark.parametrize("change, command, value", [pytest.param(*row[1:], id=row[0]) for row in NO_RUN])
def test_end_without_a_run(change, command, value, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", sys.argv)
    if change:
        change(tmp_path)
    end = command(monkeypatch)
    try:
        code = exit_of(lambda: sys.exit(end(tmp_path)))
    except Exception as error:
        code = type(error).__name__
    out, err = capsys.readouterr()
    assert (code, out, err.replace(str(tmp_path), "{folder}")) == value
