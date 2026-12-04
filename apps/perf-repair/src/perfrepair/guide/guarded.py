"""GuardedStep: the one way a part of the guide ends, as an Ending in Guide.endings; its members say what a coded error is, whether an
interrupt or a bug is theirs now, and what the end writes."""
from __future__ import annotations

import time
from dataclasses import replace

from cryptobench.shared.errors.failures import AgentFailed
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.log.emit import elapsed_ms, emit
from cryptobench.shared.log.event import END, ERROR
from cryptobench.shared.stop.codes import CODES
from cryptobench.shared.stop.ending import BUG_CODE, FAILED, INTERRUPTED, OK, Ending, ending_of
from cryptobench.shared.stop.exit_line import bug_line, said
from cryptobench.shared.stop.terminate import halt_of
from ..log import attach
from ..result.primitives import NotScreened
from ..run_dir.done_record import FAILED, STOPPED

# the pipeline reached an answer for the app: done, and an unchanged rerun skips it
TERMINAL = ("no_options", "no_replacement")
REUSED = "reused"


def halts_of(error: Exception) -> bool:
    """The provider failed or the spend cap is reached, so every later app would fail the same way."""
    return getattr(error, "halts", isinstance(error, AgentFailed))


def logged(g, ending: Ending) -> Ending:
    """A bug's line written now, its entry in g.endings replaced by the logged one."""
    bug_line(ending.error, trace=True)
    done = replace(ending, logged=True, error=None)
    g.endings[:] = [done if e is ending else e for e in g.endings]
    return done


class GuardedStep:
    """run(g, name, body): body's end classified, recorded, then ended; a body that returns an Ending hands on a nested guard's."""
    catches_interrupt = False
    goes_on = False
    where: str | None = None

    def __init__(self, counts: bool = True):
        self.counts = counts

    def run(self, g, name: str | None, body) -> Ending:
        if name is not None:
            g.step = name
            if g.record is not None and g.app_id:
                g.record.app_step(g.app_id, name)
        error, started = None, time.monotonic()
        try:
            returned = body(g)
            ending = returned if isinstance(returned, Ending) else Ending(OK, step=name, detail=returned)
        except Halt as h:
            error, ending = h, self.halted(g, h)
        except KeyboardInterrupt as e:
            if not self.catches_interrupt:
                raise
            error, ending = e, ending_of(e, step=g.step)
        except Exception as e:
            found = ending_of(e, step=g.step or self.where, counts=self.counts)
            error, ending = e, self.on_coded(g, e, found) if found.kind == FAILED else self.on_bug(g, e, found)
        if error is not None:
            g.endings.append(ending)
        if self.goes_on and ending.kind == BUG_CODE and not ending.logged:
            ending = logged(g, ending)
        try:
            self.ended(g, ending, error, elapsed_ms(started))
        except Exception as e:
            # the ending stays; the failure to record it is a bug of its own, said now
            g.endings.append(replace(ending_of(e, step=ending.step, exit=bug_line(e, trace=True)), logged=True, error=None))
        return ending

    def halted(self, g, h: Halt) -> Ending:
        return ending_of(h, step=g.step, exit=1, counts=self.counts)

    def on_coded(self, g, e: Exception, found: Ending) -> Ending:
        return self.on_bug(g, e, found)

    def on_bug(self, g, e: Exception, found: Ending) -> Ending:
        return found

    def ended(self, g, ending: Ending, error: BaseException | None, took: int) -> None:
        pass


class StepGuard(GuardedStep):
    """One guide step: its END event and status line; a coded failure is `<step>_failed`."""

    def on_coded(self, g, e: Exception, found: Ending) -> Ending:
        name = g.step
        # the generic next helps nobody once the screen has scrolled: a cause on the list names the list
        named = f"read {g.missing.path}; {CODES[found.code].next}" if isinstance(e, NotScreened) and g.missing.path else None
        h = halt_of(f"{name}_failed", str(e), stage="guide", step=name, app=g.app_id, inner=found.own, next_step=named)
        return replace(ending_of(h, step=name, exit=1, counts=self.counts), halts=halts_of(e))

    def ended(self, g, ending: Ending, error: BaseException | None, took: int) -> None:
        # prerequisites names the device folder when probe_device made it
        if g.device is not None:
            attach(g.device)
        stopped = ending.kind != OK
        detail = f"{ending.code}: {ending.detail}" if stopped else ending.detail
        emit("guide", ending.step, END, app=g.app_id, outcome="stop" if stopped else "ok", durationMs=took, detail=detail,
             data={"code": ending.code, "reported": True} if stopped else {})
        g.echo(f"guide {ending.step}: " + (f"stop {detail}" if stopped else f"ok: {detail}"))


class DetectGuard(GuardedStep):
    """A target's detect: a coded stop is silent, a bug is said now; either ends that target only."""
    goes_on = True

    def halted(self, g, h: Halt) -> Ending:
        return ending_of(h, step="detect", exit=1, counts=False)

    def on_coded(self, g, e: Exception, found: Ending) -> Ending:
        return replace(found, step="detect", exit=1, counts=False, logged=True)

    def on_bug(self, g, e: Exception, found: Ending) -> Ending:
        return replace(found, step="detect", counts=True)

    def ended(self, g, ending: Ending, error: BaseException | None, took: int) -> None:
        if error is not None:
            emit("guide", "detect", END, app=g.app_id, outcome="stop", detail=str(error))
        elif ending.detail is not None:
            emit("guide", "detect", END, app=g.app_id, outcome="ok", detail=ending.detail)


class AppGuard(GuardedStep):
    """One app: an interrupt stops it, a bug is said now, and its end is the app's one record write."""
    catches_interrupt = goes_on = True
    where = "app"

    def ended(self, g, ending: Ending, error: BaseException | None, took: int) -> None:
        if ending.kind == INTERRUPTED:
            g.record.app_failed(g.app_id, g.step or self.where, INTERRUPTED, STOPPED)
        elif ending.kind == BUG_CODE:
            g.record.app_failed(g.app_id, ending.step, f"{ending.code}: {ending.detail}")
        elif g.unasked:
            g.record.app_failed(g.app_id, "replace", f"apps.limit left {g.unasked} scopes unasked", STOPPED)
        elif ending.kind != OK and ending.code not in TERMINAL:
            g.record.app_failed(g.app_id, ending.step, f"{ending.code}: {ending.detail}")


class StageGuard(GuardedStep):
    """The device-level steps once: their end is the record's device status."""
    catches_interrupt = True

    def ended(self, g, ending: Ending, error: BaseException | None, took: int) -> None:
        if g.record is None:
            return
        if ending.kind == OK:
            g.record.device_done()
        elif ending.kind == INTERRUPTED:
            g.record.device_done(STOPPED, g.step, INTERRUPTED)
        else:
            g.record.device_done(FAILED, ending.step, f"{ending.code}: {ending.detail}")


class VersionsGuard(GuardedStep):
    """The code versions read before the apps: a coded failure is its own error line and its class's exit."""

    def on_coded(self, g, e: Exception, found: Ending) -> Ending:
        return replace(found, exit=said(found, e, event=ERROR), logged=True)
