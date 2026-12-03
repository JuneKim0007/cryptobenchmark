"""How the guide's steps end on each kind of exception: in an app's step, a device-level step, the summary and the targets' detect."""
import subprocess
from types import SimpleNamespace

import pytest
from testkit.capture import log_records
from testkit.flows.perf_repair.command import reported_run
from testkit.flows.perf_repair.model import LIBRARY, guide_ends
from testkit.flows.perf_repair.names import LATENCY
from testkit.flows.perf_repair.targets import target_ends

from cryptobench.shared.catalogue.names import NamesError
from cryptobench.shared.document.document import read_json
from cryptobench.shared.errors.failures import AgentFailed, BenchmarkRunError, CommandError, GateError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.event import BUG, END, ERROR, FINDING
from cryptobench.shared.log.events_read import read_events
from cryptobench.shared.paths import RunTree
from cryptobench.shared.stop.terminate import terminate
from perfrepair.ai.runtime.engine.budget import OverBudget, SpendCapReached
from perfrepair.app import __main__ as app_command
from perfrepair.app.facts.path_id import path_id
from perfrepair.device.coverage import Coverage
from perfrepair.grouping import __main__ as grouping
from perfrepair.guide import app_steps, device_steps, targets
from perfrepair.guide.device_steps import prerequisites
from perfrepair.failure import last_failure
from perfrepair.guide.outcome import write_outcome
from perfrepair.guide.state import Guide
from perfrepair.guide.targets import run_targets
from perfrepair.validation.failed import ValidationFailed

WARN = "warn"


def raising(error):
    def step(*_args, **_kw):
        raise error
    return step


def halting(*_args, **_kw):
    terminate("no_options", "none", stage="guide", step="s")


def in_an_app(patch, step):
    patch.setattr(app_steps, "dossier", step)


def in_a_device_step(patch, step):
    patch.setattr(targets, "DEVICE_LEVEL", (("prerequisites", prerequisites), ("grouping", step)))


def in_the_summary(patch, step):
    patch.setattr(targets, "summary", step)


def ended(base, patch, where, step):
    """The exit, run_end's outcome, the stopped guide steps, the targets' ends, each stop's or failure's (event, code, inner), bug.log's last
    line, the run record's device and first app, the guide's stop_code."""
    roots = [base.app("a"), base.app("b")]
    where(patch, step)
    g = Guide(base.run_dir, None, LATENCY, base.answer, LIBRARY, echo=lambda _: None)
    code = reported_run(base.run_dir, lambda _bind: run_targets(g, roots, False, True))
    log = RunTree(base.run_dir).log
    events = read_events(log.events)
    [record] = [read_json(p) for p in RunTree(base.run_dir).runs.glob("run_*.json")]
    stops = [(name, stop) for name, outcome, stop in guide_ends(events) if outcome == "stop" and name != "target"]
    coded = [(e.event, e.data["code"], e.data.get("inner")) for e in events
             if e.event in (FINDING, BUG, ERROR) and e.outcome != WARN and e.data.get("code")]
    bug = log.bug.read_text().splitlines()[-1] if log.bug.is_file() else None
    app = record["apps"].get(path_id(roots[0]))
    return code, events[-1].outcome, stops, [(o, c) for _, o, c in target_ends(events)], coded, bug, record["device"], \
        app and (app["status"], app.get("reason")), g.stop_code


DONE, APP_DONE, NOT_RUN = {"status": "done"}, ("done", None), ("not_run", None)
BUG_RECORD = ("bug", "bug", None)


def stops_the_app(reason, inner, after=("stop", "dossier_failed")):
    """The app's step is `dossier_failed`; after: how the next app ends, which meets the same error when it runs."""
    each = 1 if after == NOT_RUN else 2
    return (1, "exit 1", [("dossier", "dossier_failed")] * each, [("stop", "dossier_failed"), after],
            [("finding", "dossier_failed", inner)] * each, None, DONE, ("failed", f"dossier_failed: {reason}"), "dossier_failed")


def stops_the_device_stage(reason, inner):
    return (1, "exit 1", [("grouping", "grouping_failed")], [], [("finding", "grouping_failed", inner)], None,
            {"status": "failed", "step": "grouping", "reason": f"grouping_failed: {reason}"}, None, "grouping_failed")


def stops_the_summary(_reason, inner):
    return (0, "ok", [("summary", "summary_failed")], [("ok", None)] * 2, [("finding", "summary_failed", inner)], None, DONE, APP_DONE, None)


def bug_in_the_app(words, traced):
    return (70, "exit 70", [("dossier", "bug")] * 2, [("stop", "bug")] * 2, [BUG_RECORD] * 2, traced, DONE, ("failed", f"bug: {words}"), "bug")


def bug_in_the_device_stage(words, traced):
    return (70, "bug", [("grouping", "bug")], [], [BUG_RECORD], traced, {"status": "failed", "step": "grouping", "reason": f"bug: {words}"}, None, "bug")


def bug_in_the_summary(_words, traced):
    return (70, "bug", [("summary", "bug")], [("ok", None)] * 2, [BUG_RECORD], traced, DONE, APP_DONE, None)


BUGS = {in_an_app: bug_in_the_app, in_a_device_step: bug_in_the_device_stage, in_the_summary: bug_in_the_summary}
WHERE = {in_an_app: stops_the_app, in_a_device_step: stops_the_device_stage, in_the_summary: stops_the_summary}
# id, the error, its words in the record, its code
CODED = [
    ("a-refused-input", InputError("missing_file: x"), "missing_file: x", "missing_file"),
    ("a-failed-validator", ValidationFailed("items", ["bad"]), "items: 1 problem(s)\n- bad", "artifact_invalid"),
    ("a-gate-refusal", GateError("not_readable", "x"), "not_readable: x", "not_readable"),
    ("a-message-over-its-budget", OverBudget("over_budget: x"), "over_budget: x", "over_budget"),
    ("a-refused-input-without-a-code", InputError("words only"), "words only", None),
    ("a-runner-refusal", CommandError("refused_plan: x"), "refused_plan: x", "refused_plan"),
]
# the provider or the cap: every later app would stop too
HALTS = [
    ("a-provider-failure", AgentFailed("claude_cli_failed", "limit"), "claude_cli_failed: limit", "claude_cli_failed"),
    ("the-spend-cap", SpendCapReached("spend_cap_reached: used"), "spend_cap_reached: used", "spend_cap_reached"),
]
# no code: a bug, whatever its type
UNCODED = [
    ("a-value-error", ValueError("words"), "ValueError: words", "ValueError: words"),
    ("an-os-error", PermissionError(13, "denied"), "PermissionError: [Errno 13] denied", "PermissionError: [Errno 13] denied"),
    ("a-pipeline-failure-in-prose", BenchmarkRunError("pipeline exited 0"), "BenchmarkRunError: pipeline exited 0",
     "cryptobench.shared.errors.failures.BenchmarkRunError: pipeline exited 0"),
    ("a-type-error", TypeError("t"), "TypeError: t", "TypeError: t"),
]
INTERRUPT = raising(KeyboardInterrupt())
CHILD = "Command '['x']' returned non-zero exit status 3."
HALTED = [("finding", "no_options", None)]

# id, where the step runs, the step, its end
ROWS = [
    *[(f"{name}-{where.__name__}", where, raising(error), value(reason, inner))
      for where, value in WHERE.items() for name, error, reason, inner in CODED],
    *[(f"{name}-{where.__name__}", where, raising(error), value(words, traced))
      for where, value in BUGS.items() for name, error, words, traced in UNCODED],
    *[(f"{name}-in_an_app", in_an_app, raising(error), stops_the_app(reason, inner, NOT_RUN)) for name, error, reason, inner in HALTS],
    *[(f"{name}-in_a_device_step", in_a_device_step, raising(error), stops_the_device_stage(reason, inner)) for name, error, reason, inner in HALTS],
    ("a-halt-in_an_app", in_an_app, halting, (1, "exit 1", [("dossier", "no_options")] * 2, [("stop", "no_options")] * 2, HALTED * 2, None, DONE,
                                              APP_DONE, "no_options")),
    ("a-halt-in_a_device_step", in_a_device_step, halting, (
        1, "exit 1", [("grouping", "no_options")], [], HALTED, None, {"status": "failed", "step": "grouping", "reason": "no_options: none"}, None,
        "no_options")),
    ("a-halt-in_the_summary", in_the_summary, halting, (0, "ok", [("summary", "no_options")], [("ok", None)] * 2, HALTED, None, DONE, APP_DONE, None)),
    ("a-failed-child-in_a_device_step", in_a_device_step, raising(subprocess.CalledProcessError(3, ["x"])),
     stops_the_device_stage(CHILD, None)),
    ("a-failed-child-in_an_app", in_an_app, raising(subprocess.CalledProcessError(3, ["x"])),
     stops_the_app(CHILD, None)),
    ("an-interrupt-in_an_app", in_an_app, INTERRUPT, (
        130, "interrupted", [], [("stop", None)], [], None, DONE, ("stopped", "interrupted"), None)),
    ("an-interrupt-in_a_device_step", in_a_device_step, INTERRUPT, (
        130, "interrupted", [], [], [], None, {"status": "stopped", "step": "grouping", "reason": "interrupted"}, None, None)),
    ("an-interrupt-in_the_summary", in_the_summary, INTERRUPT, (130, "interrupted", [], [("ok", None)] * 2, [], None, DONE, APP_DONE, None)),
]


@pytest.mark.parametrize("where, step, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_guide_end(base, logger, monkeypatch, where, step, value):
    assert ended(base, monkeypatch, where, step) == value


def results_then_summary(base, patch, app_step, summary_step):
    """Both apps' steps and the summary replaced: the exit, run_end's outcome, the echoed app lines, stop_code, the bugs logged."""
    roots, said = [base.app("a"), base.app("b")], []
    in_the_summary(patch, summary_step)
    in_an_app(patch, app_step)
    g = Guide(base.run_dir, None, LATENCY, base.answer, LIBRARY, echo=said.append)
    code = reported_run(base.run_dir, lambda _bind: run_targets(g, roots, False, True))
    events = read_events(RunTree(base.run_dir).log.events)
    return code, events[-1].outcome, [line.split(": ")[1].split()[0] for line in said if line.startswith("app ")], g.stop_code, \
        [e.detail.split("; ")[0] for e in events if e.event == BUG]


DENIED = raising(PermissionError(13, "denied"))
DENIAL = "PermissionError: [Errno 13] denied"

# id, every app's step, the summary's -> what the run ends with
RESULTS = [
    ("an-interrupt-then-a-summary-bug", INTERRUPT, DENIED, (130, "interrupted", ["stop"], None, [DENIAL])),
    ("stopped-apps-then-a-summary-bug", halting, DENIED, (70, "bug", ["stop", "stop"], "no_options", [DENIAL])),
    ("stopped-apps-then-an-interrupted-summary", halting, INTERRUPT, (130, "interrupted", ["stop", "stop"], "no_options", [])),
    ("a-bug-in-every-app", raising(TypeError("t")), lambda _g: "", (70, "exit 70", ["stop", "stop"], "bug", ["TypeError: t"] * 2)),
    ("a-bug-then-an-interrupt", None, lambda _g: "", (130, "interrupted", ["stop", "stop"], "bug", ["TypeError: t"])),
]


def bug_then_interrupt():
    errors = iter([TypeError("t"), KeyboardInterrupt()])

    def step(*_args, **_kw):
        raise next(errors)
    return step


@pytest.mark.parametrize("app_step, summary_step, value", [pytest.param(*row[1:], id=row[0]) for row in RESULTS])
def test_the_run_s_result(base, logger, monkeypatch, app_step, summary_step, value):
    assert results_then_summary(base, monkeypatch, app_step or bug_then_interrupt(), summary_step) == value


def in_turn(*steps):
    """Each call the next step's."""
    left = iter(steps)
    return lambda *args, **kw: next(left)(*args, **kw)


def detect_fails(error):
    """The device stage with a detect whose first target raises error; the app's own step runs as it is."""
    def patched(patch):
        real = device_steps.app
        patch.setattr(device_steps, "app", in_turn(raising(error), real))
        detect = ("prerequisites", lambda g: f"{prerequisites(g)}, {len(device_steps.detect_targets(g, g.device))} found")
        patch.setattr(targets, "DEVICE_LEVEL", (detect,))
        patch.setattr(targets, "DEVICE_STAGE", (detect,))
    return patched


def then_the_stage_stops(patch):
    detect_fails(TypeError("t"))(patch)
    patch.setattr(targets, "DEVICE_LEVEL", (*targets.DEVICE_LEVEL, ("grouping", halting)))


def apps_step(step):
    return lambda patch: in_an_app(patch, step)


def both(*changes):
    return lambda patch: [change(patch) for change in changes]


def unreadable_versions(patch):
    patch.setattr(targets.finished, "code_versions", raising(InputError("missing_file: x")))


TYPE_ERROR = raising(TypeError("t"))
# id, the guide's changes, its fields -> the exit, each target's end (outcome, code), --outcome's exit and code, the record's device status
OUTCOMES = [
    ("a-detect-bug-then-good-apps", detect_fails(TypeError("t")), {}, (70, [("ok", None)] * 2, 70, "bug", "done")),
    ("a-detect-refusal-then-good-apps", detect_fails(InputError("missing_file: x")), {}, (0, [("ok", None)] * 2, 0, None, "done")),
    ("a-detect-bug-with-stop-after-device", detect_fails(TypeError("t")), {"stop_after_device": True}, (70, [], 70, "bug", "done")),
    ("a-detect-refusal-with-stop-after-device", detect_fails(InputError("missing_file: x")), {"stop_after_device": True}, (0, [], 0, None, "done")),
    ("a-detect-bug-then-a-device-stop", then_the_stage_stops, {}, (70, [], 70, "bug", "failed")),
    ("a-detect-bug-then-an-interrupt", both(detect_fails(TypeError("t")), apps_step(INTERRUPT)), {}, (130, [("stop", None)], 130, "interrupted", "done")),
    ("a-detect-bug-then-a-coded-stop", both(detect_fails(TypeError("t")), apps_step(halting)), {}, (70, [("stop", "no_options")] * 2, 70, "bug", "done")),
    ("a-coded-stop-then-a-bug", apps_step(in_turn(halting, TYPE_ERROR)), {}, (70, [("stop", "no_options"), ("stop", "bug")], 70, "bug", "done")),
    ("a-bug-then-a-coded-stop", apps_step(in_turn(TYPE_ERROR, halting)), {}, (70, [("stop", "bug"), ("stop", "no_options")], 70, "bug", "done")),
    ("a-coded-stop-then-an-interrupt", apps_step(in_turn(halting, INTERRUPT)), {}, (130, [("stop", "no_options"), ("stop", None)], 130, "interrupted", "done")),
    ("coded-stops", apps_step(halting), {}, (1, [("stop", "no_options")] * 2, 1, "no_options", "done")),
    ("a-coded-stop-then-a-summary-bug", both(apps_step(halting), lambda patch: in_the_summary(patch, DENIED)), {}, (
        70, [("stop", "no_options")] * 2, 70, "bug", "done")),
    ("an-interrupted-device-step", lambda patch: in_a_device_step(patch, INTERRUPT), {}, (130, [], 130, "interrupted", "stopped")),
    ("a-device-step-bug", lambda patch: in_a_device_step(patch, TYPE_ERROR), {}, (70, [], 70, "bug", "failed")),
    ("unreadable-code-versions", unreadable_versions, {}, (66, [], 66, "missing_file", "done")),
    ("a-detect-bug-then-unreadable-code-versions", both(detect_fails(TypeError("t")), unreadable_versions), {}, (66, [], 66, "missing_file", "done")),
]


@pytest.mark.parametrize("change, fields, value", [pytest.param(*row[1:], id=row[0]) for row in OUTCOMES])
def test_outcome_file(base, logger, monkeypatch, tmp_path, change, fields, value):
    roots = [base.app("a"), base.app("b")]
    change(monkeypatch)
    g = Guide(base.run_dir, None, LATENCY, base.answer, LIBRARY, echo=lambda _: None, targets=tuple(roots), **fields)
    code = reported_run(base.run_dir, lambda _bind: run_targets(g, roots, False, True))
    write_outcome(tmp_path / "outcome.json", g, code, last_failure())
    written = read_json(tmp_path / "outcome.json")
    events = read_events(RunTree(base.run_dir).log.events)
    [record] = [read_json(p) for p in RunTree(base.run_dir).runs.glob("run_*.json")]
    assert (code, [(o, c) for _, o, c in target_ends(events)], written["exit"], written["code"], record["device"]["status"]) == value
    assert written["deviceDone"] is (record["device"]["status"] == "done")


def in_grouping_report(patch, step):
    patch.setattr(grouping, "_file_step", step)
    patch.setattr(device_steps, "coverage", lambda _paths: Coverage(1, (), False))
    patch.setattr(targets, "DEVICE_LEVEL", (("prerequisites", prerequisites), ("grouping", device_steps.grouping)))


def in_the_app_command(patch, step):
    patch.setattr(app_command, "_app", step)


# id, the command's body replaced, its error -> as ended(): the exit, run_end, stopped steps, targets' ends, records, bug.log's last line
NESTED = [
    ("a-bug-in-grouping-report", in_grouping_report, TypeError("t"), (70, "bug", [("grouping", "bug")], [], [
        BUG_RECORD], "TypeError: t")),
    ("a-coded-error-in-grouping-report", in_grouping_report, InputError("missing_file: x"), (1, "exit 1", [("grouping", "grouping_failed")], [], [
        ("finding", "grouping_failed", "missing_file")], None)),
    ("a-bug-in-the-app-command", in_the_app_command, TypeError("t"), (
        70, "exit 70", [("app", "bug")] * 2, [("stop", "bug")] * 2, [BUG_RECORD] * 2, "TypeError: t")),
]


@pytest.mark.parametrize("where, error, value", [pytest.param(*row[1:], id=row[0]) for row in NESTED])
def test_an_in_process_command_s_failure(base, logger, monkeypatch, where, error, value):
    assert ended(base, monkeypatch, where, raising(error))[:6] == value


def in_the_app_command_s_names(patch, step):
    patch.setattr(app_command, "Names", SimpleNamespace(load=step))


def test_the_guide_s_words_for_unreadable_names(base, logger, monkeypatch):
    code, outcome, stops, _ends, coded, _bug, _device, app, _stop = ended(base, monkeypatch, in_the_app_command_s_names, raising(NamesError("names_schema: x")))
    assert (code, outcome, stops[0], coded[0], app) == (
        1, "exit 1", ("app", "app_failed"), ("finding", "app_failed", "names_schema"),
        ("failed", "app_failed: perfrepair.app exited 65: names_schema: x"))


def skipped(detail, *bugs):
    """The first target's detect is an END stop, a bug one line before it, and the second still runs."""
    return [*[("bug", b) for b in bugs], ("stop", detail), ("ok", "found")], 1, None


# id, the error the first target's app step raises -> the bugs and each target's detect end, the apps found, what escaped
DETECT = [
    *[(name, error, skipped(str(error))) for name, error, *_ in CODED + HALTS],
    ("a-halt", None, skipped("no_options: none")),
    *[(name, error, skipped(str(error), words)) for name, error, words, _ in UNCODED],
    ("an-interrupt", KeyboardInterrupt(), ([], None, "KeyboardInterrupt")),
]


@pytest.mark.parametrize("error, value", [pytest.param(*row[1:], id=row[0]) for row in DETECT])
def test_detect_end(base, monkeypatch, error, value):
    a, b = base.app("a"), base.app("b")
    g = Guide(base.run_dir, None, LATENCY, base.answer, LIBRARY, echo=lambda _: None, targets=(a, b))
    first = raising(error) if error else halting
    monkeypatch.setattr(device_steps, "app", lambda one: first() if one.app_root == a else "found")
    found = escaped = None
    with log_records("events") as events:
        try:
            found = len(device_steps.detect_targets(g, base.run_dir))
        except BaseException as e:
            escaped = type(e).__name__
    ends = [("bug" if e.event == BUG else e.outcome, e.detail) for e in events if e.event == BUG or (e.step, e.event) == ("detect", END)]
    assert (ends, found, escaped) == value
