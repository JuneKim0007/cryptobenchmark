"""reported_run: one perf-repair command run in-process as its __main__ runs it, attach() then failure.reported over its body; the exit.
guided_run: the guide's run over a built Guide as its command ends it, with its --outcome file."""
from testkit.logs import bound_step

from perfrepair import failure
from perfrepair.guide.command import GuideEnd
from perfrepair.guide.targets import run_targets
from perfrepair.log import attach


def reported_run(folder, script, *, bound="first", before=None):
    """script(bind) under failure.reported after attach() and before(); bound as testkit.logs.bound_step, the folder attach(folder)."""
    attach()
    if before is not None:
        before()
    return failure.reported(bound_step(script, lambda: attach(folder), bound))


def guided_run(folder, g, roots, outcome, device=False, reuse=True):
    """run_targets over g under GuideEnd after attach(), the folder attached first; the exit, the outcome written to outcome."""
    attach()

    def step(subject):
        attach(folder)
        return run_targets(subject, roots, device, reuse)
    return GuideEnd(outcome, lambda: g).run(step)
