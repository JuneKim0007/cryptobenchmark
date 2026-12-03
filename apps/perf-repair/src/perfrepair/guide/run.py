"""Running the guide's steps: one status line and one event per step; the first that stops ends its sequence."""
from __future__ import annotations

import time
from dataclasses import dataclass

from cryptobench.shared.errors.failures import AgentFailed
from cryptobench.shared.log.event import END
from ..log import attach
from cryptobench.shared.log.emit import elapsed_ms, emit
from ..result.primitives import NotScreened
from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.stop.codes import CODES
from cryptobench.shared.stop.exit_line import BUG_CODE, coded
from cryptobench.shared.stop.terminate import halt_of
from .app_steps import APP_DEVICE, APP_DRY
from .state import Guide


@dataclass(frozen=True)
class Stopped:
    """halts: the provider failed or the spend cap is reached, so every later app would fail the same way."""
    step: str
    code: str
    detail: str
    halts: bool = False


def _failed(g: Guide, name: str, e: Exception) -> Stopped:
    """A coded failure other than a Halt is `<step>_failed`, its own code kept as the inner one."""
    # the generic next helps nobody once the screen has scrolled: a cause on the list names the list
    named = f"read {g.missing.path}; {CODES[e.code].next}" if isinstance(e, NotScreened) and g.missing.path else None
    h = halt_of(f"{name}_failed", str(e), stage="guide", step=name, app=g.app_id, inner=code_of(e), next_step=named)
    return Stopped(name, h.code, h.detail, getattr(e, "halts", isinstance(e, AgentFailed)))


def bug_at(step: str, e: Exception) -> Stopped:
    return Stopped(step, BUG_CODE, f"{type(e).__name__}: {e}")


def run_step(g: Guide, name: str, step) -> Stopped | None:
    """An uncoded error is a bug: the step's end says so, and it goes on to who prints its traceback."""
    started, stopped, detail, bug = time.monotonic(), None, "", None
    g.step = name
    if g.record is not None and g.app_id:
        g.record.app_step(g.app_id, name)
    try:
        detail = step(g)
    except Halt as e:
        stopped = Stopped(name, e.code, e.detail)
    except Exception as e:
        stopped, bug = (_failed(g, name, e), None) if coded(e) else (bug_at(name, e), e)
    # prerequisites names the device folder when probe_device made it
    if g.device is not None:
        attach(g.device)
    outcome = "stop" if stopped else "ok"
    detail = f"{stopped.code}: {stopped.detail}" if stopped else detail
    emit("guide", name, END, app=g.app_id, outcome=outcome, durationMs=elapsed_ms(started), detail=detail,
         data={"code": stopped.code, "reported": True} if stopped else {})
    g.echo(f"guide {name}: {outcome}" + (f" {detail}" if stopped else f": {detail}"))
    if bug is not None:
        raise bug
    return stopped


def run_sequence(g: Guide, steps: tuple) -> Stopped | None:
    for name, step in steps:
        stopped = run_step(g, name, step)
        if stopped:
            return stopped
    return None


def run_app(g: Guide, device: bool) -> Stopped | None:
    """One app's steps; the device-level ones have run."""
    stopped = run_sequence(g, APP_DRY + (APP_DEVICE if device else ()))
    if not stopped and not device:
        g.echo(f"guide: dry run ends at the harness; measure with --device, or run "
               f"`python3 apps/benchmark-runner/pipeline.py --device --harness {g.paths.harness}`")
    return stopped
