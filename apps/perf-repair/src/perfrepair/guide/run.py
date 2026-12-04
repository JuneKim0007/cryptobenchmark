"""Running the guide's steps: each through StepGuard, one status line and one event per step; the first that does not end ok ends its
sequence."""
from __future__ import annotations

from cryptobench.shared.stop.ending import OK, Ending
from .app_steps import APP_DEVICE, APP_DRY
from .guarded import StepGuard
from .state import Guide

STEP = StepGuard()


def run_sequence(g: Guide, steps: tuple) -> Ending | None:
    for name, step in steps:
        ending = STEP.run(g, name, step)
        if ending.kind != OK:
            return ending
    return None


def run_app(g: Guide, device: bool) -> Ending | None:
    """One app's steps; the device-level ones have run."""
    ending = run_sequence(g, APP_DRY + (APP_DEVICE if device else ()))
    if not ending and not device:
        g.echo(f"guide: dry run ends at the harness; measure with --device, or run "
               f"`python3 apps/benchmark-runner/pipeline.py --device --harness {g.paths.harness}`")
    return ending
