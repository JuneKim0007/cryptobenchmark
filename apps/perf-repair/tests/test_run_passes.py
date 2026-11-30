"""run_passes.without, the one edit of a derived config's passes, and its two callers: a partial-only delta and perfMode's run block."""
import pytest

from perfrepair.device import run_passes
from perfrepair.device.delta_config import narrowed
from perfrepair.device.measures import DEVICE, HOST, _owned_run
from perfrepair.dto.benchmark_coverage import PARTIAL, Gap
from perfrepair.dto.perf_mode import GENERIC_MODE

PASSES = {"timing": {"samples": 3}, "energy": {"samples": 1}, "allocation": {"samples": 2}}
GAP = Gap("AES/GCM/NoPadding|SunJCE", "ENCRYPT", "notFixed", 128, 1024, "allocationCount", PARTIAL, "metric_missing", "c")


def untouched():
    run = {"seed": 1, "passes": PASSES, "passOrder": ["energy", "timing", "allocation"]}
    run_passes.without(run, {"energy"})
    return run


def owned(metrics, where):
    run = _owned_run({"metrics": metrics, "passes": PASSES, "passOrder": ["timing", "allocation"]}, GENERIC_MODE, where)
    return list(run["passes"]), run["metrics"], run["passOrder"]


@pytest.mark.parametrize("read, value", [
    (lambda: run_passes.without({"seed": 1, "passes": PASSES, "passOrder": ["energy", "timing", "allocation"]}, {"energy"}),
     {"seed": 1, "passes": {"timing": {"samples": 3}, "allocation": {"samples": 2}}, "passOrder": ["timing", "allocation"]}),
    (lambda: run_passes.without({"passes": PASSES}, {"energy"}), {"passes": {"timing": {"samples": 3}, "allocation": {"samples": 2}}}),
    (untouched, {"seed": 1, "passes": {"timing": {"samples": 3}, "energy": {"samples": 1}, "allocation": {"samples": 2}},
                 "passOrder": ["energy", "timing", "allocation"]}),
    (lambda: (lambda run: (list(run["passes"]), run["passOrder"]))(narrowed({"passes": PASSES, "passOrder": ["timing", "energy", "allocation"]}, (GAP,))),
     (["timing", "allocation"], ["timing", "allocation"])),
    (lambda: (lambda p, _m, o: (p, o))(*owned(["TIME"], HOST)), (["timing", "energy"], ["timing"])),
    (lambda: owned(["TIME", "ALLOCATION"], DEVICE)[1:], (["TIME", "ALLOCATION"], ["timing", "allocation"])),
], ids=["without-drops-passes-and-order", "without-no-authored-order", "without-leaves-its-input", "partial-delta-narrows-pass-order",
        "perf-mode-drops-allocation-with-its-metric", "perf-mode-keeps-allocation-on-a-device"])
def test_passes(read, value):
    assert read() == value
