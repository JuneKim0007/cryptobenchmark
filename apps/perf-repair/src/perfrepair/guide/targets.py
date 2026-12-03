"""The guide over its apps: the device-level steps once, each app isolated, a report summary and one line per app."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from ..device.missing_rows import measured_rows, site_rows
from cryptobench.shared.errors.glossary import exit_of
from cryptobench.shared.log.event import END, ERROR
from cryptobench.shared.stop.exit_line import BUG_CODE, bug_line, coded, exit_line
from cryptobench.shared.log.emit import emit
from ..run_dir.done_record import FAILED, STOPPED
from cryptobench.shared.stop.terminate import halt_of
from . import finished
from .device_steps import DEVICE_LEVEL, DEVICE_STAGE, summary
from .run import Stopped, bug_at, run_app, run_sequence, run_step
from .state import Guide
from .target_file import refused

OK, REUSED, STOP, NOT_RUN = "ok", "reused", "stop", "not_run"
# the pipeline reached an answer for the app: done, and an unchanged rerun skips it
TERMINAL = ("no_options", "no_replacement")


@dataclass(frozen=True)
class AppResult:
    app: str
    status: str
    detail: str = ""
    halts: bool = False
    code: str | None = None
    step: str | None = None
    interrupted: bool = False

    @property
    def line(self) -> str:
        return f"app {self.app}: {self.status}" + (f" {self.detail}" if self.detail else "")


def _stopped(app: str, s: Stopped) -> AppResult:
    return AppResult(app, STOP, f"{s.code} at {s.step}: {s.detail}", s.halts, s.code, s.step)


def _reused(g: Guide) -> AppResult:
    # a reused app's sites still stand, and this run's list starts empty
    g.missing.put(f"sites {g.app_id}", site_rows(g.device, g.app_id))
    g.missing.put(f"measured {g.app_id}", measured_rows(g.device, g.app_id))
    outcome = g.record.app_reused(g.app_id)
    return AppResult(g.app_id, REUSED, f"({outcome})" if outcome not in ("", OK) else "")


def _attempt(g: Guide, device: bool, reuse: bool) -> AppResult:
    # --refresh runs a done app again
    if reuse and not g.refresh and g.record.is_done(g.app_id, finished.inputs(g, device)):
        return _reused(g)
    stopped = run_app(g, device)
    if g.unasked:
        g.record.app_failed(g.app_id, "replace", f"apps.limit left {g.unasked} scopes unasked", STOPPED)
    elif stopped is None or stopped.code in TERMINAL:
        # read again: the run wrote the scopes it ended with
        g.record.app_done(g.app_id, finished.inputs(g, device), stopped.code if stopped else OK)
    else:
        g.record.app_failed(g.app_id, stopped.step, f"{stopped.code}: {stopped.detail}")
    return _stopped(g.app_id, stopped) if stopped else AppResult(g.app_id, OK)


def _missing(g: Guide, root: Path) -> AppResult:
    h = halt_of("target_missing", f"{root} is no folder; its earlier results stay", stage="guide", step="target",
                app=g.app_id)
    return AppResult(g.app_id, STOP, str(h), code=h.code)


def _one(base: Guide, root: Path, device: bool, reuse: bool) -> AppResult:
    g = replace(base, app_root=root, mode=base.app_modes.get(root, base.mode), step=None, unasked=0)
    if not root.is_dir():
        return _missing(g, root)
    try:
        return _attempt(g, device, reuse)
    except KeyboardInterrupt:
        g.record.app_failed(g.app_id, g.step or "app", "interrupted", STOPPED)
        return AppResult(g.app_id, STOP, f"interrupted at {g.step or 'app'}", step=g.step, interrupted=True)
    except Exception as e:
        # logged with its traceback; the others still run
        bug_line(e, trace=True)
        stopped = bug_at(g.step or "app", e)
        g.record.app_failed(g.app_id, stopped.step, f"{stopped.code}: {stopped.detail}")
        return _stopped(g.app_id, stopped)


def _not_run(base: Guide, root: Path, halted: AppResult) -> AppResult:
    return AppResult(replace(base, app_root=root).app_id, NOT_RUN, f"{halted.app} stopped on {halted.code}, which every app would")


def _refused(base: Guide) -> list[AppResult]:
    """Each path entry that is no app, as its stop; a root's skipped candidates are no app's result."""
    results = []
    for s in base.target_set.skipped if base.target_set else ():
        if s.stops:
            app, h = refused(s)
            results.append(AppResult(app, STOP, str(h), code=h.code))
            _emit(results[-1])
    return results


def _emit(result: AppResult) -> None:
    # a stopped app's line is the one its terminate or bug event wrote
    emit("guide", "target", END, app=result.app, outcome=result.status, detail=result.detail,
         data={k: v for k, v in (("code", result.code), ("step", result.step), ("reported", result.status == STOP)) if v})


def _device_stage(base: Guide) -> bool:
    """The device-level steps and their record; True when one stopped."""
    try:
        stopped = run_sequence(base, DEVICE_STAGE if base.stop_after_device else DEVICE_LEVEL)
    except KeyboardInterrupt:
        if base.record is not None:
            base.record.device_done(STOPPED, base.step, "interrupted")
        raise
    except Exception as e:
        _device_ended(base, bug_at(base.step, e))
        raise
    _device_ended(base, stopped)
    return stopped is not None


def _device_ended(base: Guide, stopped: Stopped | None) -> None:
    if base.record is not None:
        base.record.device_done(*((FAILED, stopped.step, f"{stopped.code}: {stopped.detail}") if stopped else ()))
    base.stop_code = stopped.code if stopped else None


def run_targets(base: Guide, roots: list[Path], device: bool, reuse: bool) -> int:
    """reuse: an app whose inputs match its record is not run again. Exit 0 only if every app reached its last step, 70 if one, or a target's detect, ended in a bug.
    Ctrl-C ends the loop at that app; the summary, index and its line are still written, then it is raised again."""
    try:
        return _targets(base, roots, device, reuse)
    finally:
        if base.record is not None:
            base.record.close()


def _targets(base: Guide, roots: list[Path], device: bool, reuse: bool) -> int:
    if _device_stage(base):
        return _exit(base, [], 1)
    if base.stop_after_device:
        return _exit(base, [], 0)
    # here, not per app: a failed read is one coded line, never a bug on an app that just finished
    try:
        base.code_versions = finished.code_versions(base) if roots else {}
    except Exception as e:
        # its coded line still; a detect bug's 70 outranks its exit as it outranks an app's
        if not (base.detect_bug and coded(e)):
            raise
        return _exit(base, [], exit_line(e, event=ERROR))
    results = _refused(base)
    halted = None
    for root in roots:
        result = _not_run(base, root, halted) if halted else _one(base, root, device, reuse)
        results.append(result)
        halted = halted or (result if result.halts else None)
        _emit(result)
        if result.interrupted:
            break
    interrupted = any(r.interrupted for r in results)
    base.stop_code = next((r.code for r in results if r.code), None)
    try:
        run_step(base, "summary", summary)
    except Exception as e:
        if not interrupted:
            raise
        bug_line(e, trace=True)
    finally:
        for result in results:
            base.echo(result.line)
    if interrupted:
        raise KeyboardInterrupt
    return _exit(base, results, 0 if all(r.status in (OK, REUSED) for r in results) else 1)


def _exit(base: Guide, results: list[AppResult], code: int) -> int:
    """code, unless a bug in an app or in a target's detect outranks it."""
    return exit_of(BUG_CODE) if base.detect_bug or any(r.code == BUG_CODE for r in results) else code
