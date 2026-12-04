"""The guide over its apps: the device-level steps once, each app isolated, a report summary and one line per app; conclude(), the exit
the endings decide."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from cryptobench.shared.log.emit import emit
from cryptobench.shared.log.event import END
from cryptobench.shared.stop.ending import FAILED, OK, Ending, ending_of, precedence
from cryptobench.shared.stop.exit_line import BUG_CODE, INTERRUPTED
from cryptobench.shared.stop.terminate import halt_of
from ..device.missing_rows import measured_rows, site_rows
from . import finished
from .device_steps import DEVICE_LEVEL, DEVICE_STAGE, summary
from .guarded import REUSED, TERMINAL, AppGuard, StageGuard, StepGuard, VersionsGuard, logged
from .run import run_app, run_sequence
from .state import Guide
from .target_file import refused

STOP, NOT_RUN = "stop", "not_run"
# a failed summary is reported, and leaves the exit to the apps
SUMMARY = StepGuard(counts=False)


@dataclass(frozen=True)
class AppResult:
    app: str
    status: str
    detail: str = ""
    ending: Ending = Ending(OK)

    interrupted = property(lambda self: self.ending.kind == INTERRUPTED)
    halts = property(lambda self: self.ending.halts)
    code = property(lambda self: None if self.interrupted else self.ending.code)
    step = property(lambda self: self.ending.step if self.status == STOP else None)

    @property
    def line(self) -> str:
        return f"app {self.app}: {self.status}" + (f" {self.detail}" if self.detail else "")


def _result(app: str, ending: Ending) -> AppResult:
    if ending.kind == OK:
        return AppResult(app, REUSED if ending.step == REUSED else OK, ending.detail or "", ending)
    if ending.kind == INTERRUPTED:
        return AppResult(app, STOP, f"interrupted at {ending.step or AppGuard.where}", ending)
    return AppResult(app, STOP, f"{ending.code} at {ending.step}: {ending.detail}", ending)


def _reused(g: Guide) -> Ending:
    # a reused app's sites still stand, and this run's list starts empty
    g.missing.put(f"sites {g.app_id}", site_rows(g.device, g.app_id))
    g.missing.put(f"measured {g.app_id}", measured_rows(g.device, g.app_id))
    outcome = g.record.app_reused(g.app_id)
    return Ending(OK, step=REUSED, detail=f"({outcome})" if outcome not in ("", OK) else "")


def _attempt(g: Guide, device: bool, reuse: bool) -> Ending:
    # --refresh runs a done app again
    if reuse and not g.refresh and g.record.is_done(g.app_id, finished.inputs(g, device)):
        return _reused(g)
    ending = run_app(g, device) or Ending(OK)
    if not g.unasked and (ending.kind == OK or ending.code in TERMINAL):
        # read again: the run wrote the scopes it ended with
        g.record.app_done(g.app_id, finished.inputs(g, device), ending.code or OK)
    return ending


def _decided(g: Guide, ending: Ending) -> Ending:
    """A stop decided without an exception, recorded with the others."""
    g.endings.append(ending)
    return ending


def _missing(g: Guide, root: Path) -> AppResult:
    h = halt_of("target_missing", f"{root} is no folder; its earlier results stay", stage="guide", step="target",
                app=g.app_id)
    return AppResult(g.app_id, STOP, str(h), _decided(g, ending_of(h, exit=1)))


def _one(base: Guide, root: Path, device: bool, reuse: bool) -> AppResult:
    g = replace(base, app_root=root, mode=base.app_modes.get(root, base.mode), step=None, unasked=0)
    if not root.is_dir():
        return _missing(g, root)
    return _result(g.app_id, AppGuard().run(g, None, lambda one: _attempt(one, device, reuse)))


def _not_run(base: Guide, root: Path, halted: AppResult) -> AppResult:
    ending = _decided(base, Ending(FAILED, exit=1, logged=True))
    return AppResult(replace(base, app_root=root).app_id, NOT_RUN, f"{halted.app} stopped on {halted.code}, which every app would", ending)


def _refused(base: Guide) -> list[AppResult]:
    """Each path entry that is no app, as its stop; a root's skipped candidates are no app's result."""
    results = []
    for s in base.target_set.skipped if base.target_set else ():
        if s.stops:
            app, h = refused(s)
            results.append(AppResult(app, STOP, str(h), _decided(base, ending_of(h, exit=1))))
            _emit(results[-1])
    return results


def _emit(result: AppResult) -> None:
    # a stopped app's line is the one its terminate or bug event wrote
    emit("guide", "target", END, app=result.app, outcome=result.status, detail=result.detail,
         data={k: v for k, v in (("code", result.code), ("step", result.step), ("reported", result.status == STOP)) if v})


def _versions(g: Guide, roots: list[Path]) -> None:
    # here, not per app: a failed read is one coded line, never a bug on an app that just finished
    g.code_versions = finished.code_versions(g) if roots else {}


def conclude(g: Guide) -> int:
    """The exit precedence gives; every other unlogged bug is said first, then an unlogged ending (an interrupt, the first bug) is raised."""
    final = precedence(g.endings)
    if final.kind == BUG_CODE:
        final = next((e for e in g.endings if e.kind == BUG_CODE and not e.logged), final)
    _said(g, final)
    if not final.logged:
        raise final.error
    return final.exit


def _said(g: Guide, final: Ending) -> None:
    for ending in list(g.endings):
        if ending is not final and ending.kind == BUG_CODE and not ending.logged:
            logged(g, ending)


def run_targets(base: Guide, roots: list[Path], device: bool, reuse: bool) -> int:
    """reuse: an app whose inputs match its record is not run again. The exit is conclude's: 0 only if every app reached its last step.
    Ctrl-C ends the loop at that app; the summary, index and its line are still written, then it is raised again."""
    try:
        return _targets(base, roots, device, reuse)
    except KeyboardInterrupt as e:
        # an interrupt while an end was written, or in the summary: it joins the endings and the unlogged bugs are said
        interrupt = next((x for x in base.endings if x.error is e), None)
        if interrupt is None:
            interrupt = ending_of(e, step=base.step)
            base.endings.append(interrupt)
        _said(base, interrupt)
        raise
    finally:
        if base.record is not None:
            base.record.close()


def _targets(base: Guide, roots: list[Path], device: bool, reuse: bool) -> int:
    stage = StageGuard().run(base, None, lambda g: run_sequence(g, DEVICE_STAGE if g.stop_after_device else DEVICE_LEVEL) or Ending(OK))
    if stage.kind != OK or base.stop_after_device:
        return conclude(base)
    if VersionsGuard().run(base, None, lambda g: _versions(g, roots)).kind != OK:
        return conclude(base)
    results = _refused(base)
    halted = None
    for root in roots:
        result = _not_run(base, root, halted) if halted else _one(base, root, device, reuse)
        results.append(result)
        halted = halted or (result if result.halts else None)
        _emit(result)
        if result.interrupted:
            break
    try:
        SUMMARY.run(base, "summary", summary)
    finally:
        for result in results:
            base.echo(result.line)
    return conclude(base)
