"""The files a fake-phone device run leaves in its device folder, manifest included, as a sorted list."""
import pytest
import yaml

from cryptobench.shared.results.manifest import manifest
from test_device_benchmark_flow import DUMP, MEASURED, measured
from testkit.fakes.device import PROBE

COMMON = ["benchmark/benchmark.json", "configuration/effective.yaml", "discovery/probe_1.yaml", "discovery/trial_1.yaml", "global.yaml",
          "manifest.yaml", "preparation/prepared.yaml", "preparation/skipped.yaml", "validation.yaml"]
PROCESS = ("benchmark.json", "benchmarkData.json", "cases/a.json", "cases/b.json", "clocks.yaml", "order.txt", "thermal.json")


@pytest.mark.parametrize("run, phone, files, keys", [
    ({}, {"thermal": DUMP}, ["benchmark/benchmarkData.json", "benchmark/cases/a.json", "benchmark/cases/b.json", "benchmark/clocks.yaml",
                             "benchmark/order.txt", "benchmark/thermal.json", "benchmark/blocks/block-1.yaml"],
     ["effective", "clocks", "prepared", "skipped", "benchmark", "probe"]),
    ({"processRepetitions": 2}, {}, [f"benchmark/process-{n}/{name}" for n in (1, 2) for name in PROCESS] + ["benchmark/blocks/block-1.yaml"], None),
    (MEASURED, {}, [f"benchmark/{folder}/{name}" for folder in ("energy", "timing") for name in PROCESS]
     + [f"benchmark/{folder}/blocks/block-1.yaml" for folder in ("energy", "timing")]
     + ["benchmark/energy/energy.json", "benchmark/energy/energy-samples.yaml", "benchmark/energy/traces/rails.pftrace", "discovery/energy.yaml"], None),
], ids=["one-pass-one-process-per-case", "two-repetitions", "an-energy-and-a-timing-pass"])
def test_result_tree(tmp_path, monkeypatch, run, phone, files, keys):
    _phone, written, problems, results = measured(tmp_path, monkeypatch, run, **phone)
    written["probe"] = results / "discovery/probe_1.yaml"
    written["probe"].write_text(yaml.safe_dump(PROBE))
    (results / "global.yaml").write_text("schemaVersion: 1\n")
    manifest(results, "device", results / "global.yaml", written, problems)
    assert sorted(p.relative_to(results).as_posix() for p in results.rglob("*") if p.is_file()) == sorted(COMMON + files)
    assert keys is None or list(written) == keys
