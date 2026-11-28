"""run_passes.without, the one edit of a derived config's passes, and its two callers: a partial-only delta and perfMode's run block."""
from perfrepair.device import run_passes
from perfrepair.device.delta_config import narrowed
from perfrepair.device.measures import DEVICE, HOST, _owned_run
from perfrepair.dto.benchmark_coverage import PARTIAL, Gap
from perfrepair.dto.perf_mode import GENERIC_MODE

PASSES = {"timing": {"samples": 3}, "energy": {"samples": 1}, "allocation": {"samples": 2}}


def test_passes_and_an_authored_pass_order_lose_the_same_names():
    run = {"seed": 1, "passes": PASSES, "passOrder": ["energy", "timing", "allocation"]}
    assert run_passes.without(run, {"energy"}) == {"seed": 1, "passes": {"timing": {"samples": 3}, "allocation": {"samples": 2}},
                                                   "passOrder": ["timing", "allocation"]}
    assert run_passes.without({"passes": PASSES}, {"energy"}) == {"passes": {"timing": {"samples": 3}, "allocation": {"samples": 2}}}
    assert run == {"seed": 1, "passes": PASSES, "passOrder": ["energy", "timing", "allocation"]}


def test_a_partial_delta_narrows_pass_order_with_its_passes():
    gap = Gap("AES/GCM/NoPadding|SunJCE", "ENCRYPT", "notFixed", 128, 1024, "allocationCount", PARTIAL, "metric_missing", "c")
    run = narrowed({"passes": PASSES, "passOrder": ["timing", "energy", "allocation"]}, (gap,))
    assert (list(run["passes"]), run["passOrder"]) == (["timing", "allocation"], ["timing", "allocation"])


def test_perf_mode_drops_the_allocation_pass_from_pass_order_when_its_metric_goes():
    owned = _owned_run({"metrics": ["TIME"], "passes": PASSES, "passOrder": ["timing", "allocation"]}, GENERIC_MODE, HOST)
    assert (list(owned["passes"]), owned["passOrder"]) == (["timing", "energy"], ["timing"])
    kept = _owned_run({"metrics": ["TIME", "ALLOCATION"], "passes": PASSES, "passOrder": ["timing", "allocation"]}, GENERIC_MODE, DEVICE)
    assert (kept["metrics"], kept["passOrder"]) == (["TIME", "ALLOCATION"], ["timing", "allocation"])
