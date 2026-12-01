"""cryptobench.shared.stop against perf-repair: the code table against every raise site, the guide steps and settings rows; terminate's actions and the stops.<code> resolution."""
import ast
import logging
import re
from pathlib import Path

import pytest

from perfrepair.config.load import load
from perfrepair.config.stops import install_stops
from perfrepair.guide.app_steps import APP_DEVICE, APP_DRY
from perfrepair.guide.device_steps import DEVICE_LEVEL
from cryptobench.shared.log.event import FINDING
from perfrepair.inputs.table import STOP_ROWS
from perfrepair.log.status import status_line
from cryptobench.shared.errors.glossary import STOP
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.stop.codes import CODES, OVERRIDABLE
from cryptobench.shared.stop.terminate import terminate
from testkit.capture import log_records

SRC = Path(__file__).parents[1] / "src" / "perfrepair"
CODED = re.compile(r"^([a-z][a-z0-9]*(?:_[a-z0-9]+)+|[a-z]+)(?::|$)")
# reasons a single edit is rejected for, recorded in edits.json; never a command's stop
EXEMPT = {"Rejected", "ArgumentTypeError"}
ANY = "[a-z0-9_]+"


def _first(node: ast.Call) -> ast.expr | None:
    return node.args[0] if node.args else None


def _pattern(arg: ast.expr | None) -> str | None:
    """A literal's code, or an f-string's code with `{...}` as any word: `{s}_failed` → `[a-z0-9_]+_failed`; one word
    is a code only as the whole literal (`InputError("invalid", ...)`), since `families: ...` is prose."""
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        found = CODED.match(arg.value)
        whole = found and (("_" in found.group(1)) or found.group(1) == arg.value)
        return re.escape(found.group(1)) if whole else None
    if isinstance(arg, ast.JoinedStr):
        text = "".join(re.escape(v.value) if isinstance(v, ast.Constant) else ANY for v in arg.values)
        found = re.match(r"^((?:\[a-z0-9_\]\+|[a-z0-9_])+)(?::|$|\\ )", text)
        code = found.group(1) if found else ""
        return code if "_" in code.replace(ANY, "") else None
    return None


def raised_codes() -> dict[str, list[str]]:
    """Per code pattern, its sites: terminate's first argument, and every raise whose message starts with a code."""
    found: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            call = node.exc if isinstance(node, ast.Raise) else node if isinstance(node, ast.Call) else None
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, "id", getattr(call.func, "attr", ""))
            if isinstance(node, ast.Call) and name != "terminate" or name in EXEMPT:
                continue
            pattern = _pattern(_first(call))
            if pattern:
                found.setdefault(pattern, []).append(f"{path.relative_to(SRC)}:{node.lineno}")
    return found


def unlisted_codes():
    return {p: sites for p, sites in raised_codes().items() if not any(re.fullmatch(p, c) for c in CODES)}


def plain_coded_raises():
    # TypeError is a programming error: outside FAILURES, so a bug with a traceback, never read for a code
    plain = {"ValueError", "RuntimeError", "OSError", "FileNotFoundError"}
    return [f"{path.relative_to(SRC)}:{node.lineno}" for path in sorted(SRC.rglob("*.py"))
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)
            and getattr(node.exc.func, "id", "") in plain and _pattern(_first(node.exc))]


def guide_codes():
    steps = [name for name, _ in DEVICE_LEVEL + APP_DRY + APP_DEVICE] + ["summary"]
    return {f"{s}_failed" for s in steps} == {c for c, v in CODES.items() if c.endswith("_failed") and v.next == CODES["app_failed"].next}


# id, the read over the sources and tables, its value
TABLE = [
    ("raise-sites-found", lambda: len(raised_codes()) > 0, True),
    ("every-code-raised-anywhere-is-in-the-table", unlisted_codes, {}),
    ("a-raised-code-is-carried-by-its-exception-type", plain_coded_raises, []),
    ("the-failed-codes-with-the-guide-steps-next-are-the-guide-steps", guide_codes, True),
    ("every-overridable-code-has-a-settings-row", lambda: set(STOP_ROWS) == {c.code for c in OVERRIDABLE}, True),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in TABLE])
def test_code_table(read, value):
    assert read() == value


def fire(code, **kw):
    return terminate(code, "d", stage="device", step="s", **kw)


def fired(tmp_path, caplog, stops, code, times, **kw):
    """terminate called times over, after perfrepair.yaml's stops (None: no file); each outcome is its return or the Halt."""
    if stops is not None:
        path = tmp_path / "perfrepair.yaml"
        path.write_text(stops)
        install_stops(load(path, {}, {}))
    outcomes = []
    with log_records("events") as events:
        for _ in range(times):
            try:
                outcomes.append(fire(code, **kw))
            except Halt as e:
                outcomes.append(e)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    return outcomes, list(events), warnings


def halted(outcomes, events, _warnings):
    [halt], [event] = outcomes, events
    return (halt.code, halt.next_step == CODES["perf_mode_unmeasured"].next, event.event == FINDING, event.outcome == STOP,
            event.data["code"], status_line(event).startswith("perf_mode_unmeasured "))


def warned(outcomes, events, _warnings):
    line = status_line(events[0])
    return outcomes, line.startswith("not_on_device "), "warn" in line


# id, stops in perfrepair.yaml, the code, calls, its keywords, the read of (outcomes, events, warnings), its value
TERMINATE = [
    ("a-default-stop-is-one-event-then-a-halt", None, "perf_mode_unmeasured", 1, {}, halted,
     ("perf_mode_unmeasured", True, True, True, "perf_mode_unmeasured", True)),
    ("a-default-warning-returns-and-says-so", None, "not_on_device", 1, {"item": "P", "app": "a"}, warned, (["warn"], True, True)),
    ("stops-warn-turns-an-overridable-stop-into-a-warning", "stops: {perf_mode_unmeasured: warn}\n", "perf_mode_unmeasured", 1, {},
     lambda o, _e, _w: o, ["warn"]),
    ("a-fixed-code-ignores-the-setting-with-one-warning", "stops: {charter_mismatch: warn}\n", "charter_mismatch", 2, {},
     lambda o, _e, w: ([type(x).__name__ for x in o], [m.split(",")[0] for m in w]), (["Halt", "Halt"], ["stop_fixed: stops.charter_mismatch warn"])),
    ("a-malformed-value-warns-and-takes-the-default", "stops: {not_on_device: maybe}\n", "not_on_device", 1, {},
     lambda o, _e, w: (o, any(m.startswith("invalid_ignored: stops.not_on_device") for m in w)), (["warn"], True)),
    ("an-action-the-code-does-not-allow-is-malformed", "stops: {bundled_missing: skip}\n", "bundled_missing", 1, {}, lambda o, _e, _w: o, ["warn"]),
]


@pytest.mark.parametrize("stops, code, times, kw, read, value", [pytest.param(*row[1:], id=row[0]) for row in TERMINATE])
def test_terminate(tmp_path, caplog, stops, code, times, kw, read, value):
    assert read(*fired(tmp_path, caplog, stops, code, times, **kw)) == value
