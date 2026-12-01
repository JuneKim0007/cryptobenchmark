"""reported_run: one perf-repair command run in-process as its __main__ runs it, attach() then failure.reported over its body; the exit."""
from testkit.logs import bound_step

from perfrepair import failure
from perfrepair.log import attach


def reported_run(folder, script, *, bound="first", before=None):
    """script(bind) under failure.reported after attach() and before(); bound as testkit.logs.bound_step, the folder attach(folder)."""
    attach()
    if before is not None:
        before()
    return failure.reported(bound_step(script, lambda: attach(folder), bound))
