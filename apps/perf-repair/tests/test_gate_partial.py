"""The gate's partial and low_quality classes and the merge's per-case sample check, on the recorded results and the fake
pipeline; a real device run is not exercised here."""
from dataclasses import replace

import pytest
from helpers import summary
from testkit.flows.perf_repair.recorded import ran_with
from cryptobench.shared.paths import RunTree
from perfrepair.device.delta import _drift
from perfrepair.device.delta_config import narrowed, write_delta_config
from perfrepair.device.delta_merge import merge_delta
from perfrepair.device.measured_check import measured_check
from perfrepair.device.setup_fingerprint import differing, without_narrowed
from perfrepair.dto.benchmark_coverage import LOW_QUALITY, MEASURED, PARTIAL, Gap
from perfrepair.dto.perf_mode import GENERIC_MODE
from cryptobench.shared.document.document import read_json
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.errors.input_error import InputError
from testkit.flows.perf_repair.gate import gate, rewrite, staged_copy
from testkit.files import yaml_file
from testkit.flows.perf_repair.names import GCM, GCM_SLOW, SHA
from testkit.flows.perf_repair.steps import edit_yaml


def _plan_allocation(device):
    edit_yaml(device / "preparation/prepared.yaml", lambda prepared: [c.update(metrics=["TIME", "ALLOCATION"]) for c in prepared["cases"]])


def test_a_partial_case_gets_only_its_missing_metric_and_keeps_its_samples(device, monkeypatch):
    _plan_allocation(device)
    monkeypatch.setenv("FAKE_METRICS", "1")
    monkeypatch.setenv("FAKE_FILL", "1")
    before = {c["id"]: c for c in read_json(device / "benchmark/benchmark.json")["cases"]}
    (coverage, merged), _ = gate(device, GCM_SLOW, perf=GENERIC_MODE)
    assert merged and coverage.items() == {GCM_SLOW: MEASURED}
    manifest = read_yaml(RunTree(device).manifest)
    after = {c["id"]: c for c in read_json(device / manifest["files"]["benchmark"])["cases"]}
    assert after["g_slow"]["metrics"]["timeNs"] == before["g_slow"]["metrics"]["timeNs"]
    assert "allocationCount" in after["g_slow"]["metrics"] and after["g_fast"] == before["g_fast"]
    assert manifest["deltas"][0]["filled"] == {"g_slow": ["allocationCount"]}


def test_a_missing_variant_beside_a_measured_one_is_partial(device):
    def fixed_beside(prepared):
        g_fast = next(c for c in prepared["cases"] if c["id"] == "g_fast")
        g_fast["variant"] = "notFixed"
        prepared["cases"].append({**g_fast, "id": "g_fast_fixed", "variant": "fixed"})
    edit_yaml(device / "preparation/prepared.yaml", fixed_beside)
    seen = measured_check(device, frozenset({GCM}), GENERIC_MODE)
    [gap] = [g for g in seen.gaps if g.case == "g_fast_fixed"]
    assert gap.gap == PARTIAL and gap.variant == "fixed" and gap.reason.startswith("variant_missing")


def test_too_few_runs_is_coded_and_spends_no_delta(device):
    def one_run(doc):
        doc["cases"][2]["metrics"]["timeNs"]["runs"] = [50]
    rewrite(device, "benchmark/benchmark.json", one_run)
    (coverage, merged), lines = gate(device, SHA)
    assert not merged and coverage.items() == {SHA: LOW_QUALITY} and coverage.delta() == ()
    assert coverage.gaps[0].action == "coded" and "1 runs" in coverage.gaps[0].reason and not any(line.startswith("delta:") for line in lines)


def test_an_anchor_with_too_few_runs_checks_nothing():
    one_run = replace(summary(5.0), n=1, processes=((5.0,),))
    assert _drift({"a": {"timeNs": one_run}}, {"a": {"timeNs": summary(5.0)}}, {"a"}) == ((), 0)


def _added_item(device, staged, harness, stored_harness=None):
    """A case of an item the stored benchmark has no case of, planned with `harness`."""
    doc = read_json(staged / "benchmark/benchmark.json")
    doc["cases"].append({**doc["cases"][0], "id": "new", "provider": "New"})
    doc["cases"][-1]["metrics"] = {"timeNs": {**doc["cases"][0]["metrics"]["timeNs"], "runs": [1.0] * 7}}
    yaml_file(staged / "benchmark/benchmark.json", doc)
    for folder in (device, staged):
        def planned(plan, folder=folder):
            plan["cases"] = [{**c, "harness": stored_harness} for c in plan["cases"]] + ([{"id": "new", "harness": harness}] if folder == staged else [])
        edit_yaml(folder / "preparation/prepared.yaml", planned)


def seven_runs(device, staged):
    doc = read_json(staged / "benchmark/benchmark.json")
    doc["cases"][-1]["metrics"]["timeNs"]["runs"] = [1.0] * 7
    yaml_file(staged / "benchmark/benchmark.json", doc)
    return {"added"}


def one_process_file(device, staged):
    edit_yaml(RunTree(staged).manifest, lambda manifest: manifest["files"].update(processes=["benchmark/benchmark.json"]))
    return {"added"}


# id, the delta's change (returns the cases merged) -> the merge's refusal
@pytest.mark.parametrize("change, refusal", [
    pytest.param(seven_runs, "merge_refused: unequal_samples: added.timeNs: runs [7] in the delta, [5] stored", id="a-case-with-another-sample-count"),
    pytest.param(lambda d, s: _added_item(d, s, {"iterations": 50}, {"iterations": 50}) or {"new"}, "merge_refused: unequal_samples: new.timeNs: runs [7] in the delta, [3] stored",
                 id="a-new-item-s-case-is-held-to-the-stored-cases-planned-alike"),
    pytest.param(one_process_file, "merge_refused: unequal_samples: added.allocationCount: per process [3, 3] in the delta, [3] stored", id="another-process-file-count-by-its-cases-samples"),
])
def test_merge_refused(device, tmp_path, change, refusal):
    staged = staged_copy(device, tmp_path)
    cases = change(device, staged)
    with pytest.raises(InputError) as e:
        merge_delta(device, staged, cases, "s", "checked")
    assert str(e.value) == refusal


def test_a_merge_takes_a_new_items_own_override_of_its_samples(device, tmp_path):
    staged = staged_copy(device, tmp_path)
    _added_item(device, staged, {"iterations": 7}, {"iterations": 50})
    assert merge_delta(device, staged, {"new"}, "s", "checked").added == ("new",)


def _partial(item, metric="allocationCount", variant="notFixed"):
    return Gap(item, "ENCRYPT", variant, 128, 1024, metric, PARTIAL, "metric_missing", "c")


def test_a_partial_only_delta_narrows_passes_and_variants(device, tmp_path):
    config = tmp_path / "global.yaml"
    edit_yaml(config, lambda doc: doc.update(run={"variants": ["fixed", "notFixed"], "passes": {
        "timing": {"samples": 3}, "energy": {"samples": 1}, "allocation": {"samples": 2}}}))
    document = read_yaml(config)
    ran_with(device, config)
    run = narrowed(document["run"], (_partial(GCM_SLOW),))
    assert run == {"variants": ["notFixed"], "passes": {"timing": {"samples": 3}, "allocation": {"samples": 2}}}
    written = read_yaml(write_delta_config(config, device, {GCM_SLOW}, run))
    assert written["run"]["passes"] == run["passes"]
    assert narrowed(document["run"], (_partial(GCM_SLOW), Gap(SHA, "*", "*", None, None, "*", "lost", "x"))) is None


def test_a_narrowed_delta_differs_only_in_what_it_left_out():
    stored = {"run.variants": ["fixed", "notFixed"], "run.passes.timing.samples": 3, "run.passes.energy.samples": 1}
    now = {"run.variants": ["notFixed"], "run.passes.timing.samples": 3}
    assert differing(*without_narrowed(stored, now)) == []
    assert differing(*without_narrowed(stored, {**now, "run.passes.timing.samples": 4})) != []
    assert differing(*without_narrowed(stored, {**now, "run.variants": ["other"]})) != []
