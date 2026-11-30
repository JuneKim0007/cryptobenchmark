import json

import pytest
import yaml

from cryptobench.pipeline.orchestrator import index
from cryptobench.pipeline.orchestrator.summary import Row

FROM = {"testSet": "/s/tier1.yaml", "includes": [{"index": 0, "type": "Mac", "name": "HmacSHA256"}]}


def unit(tmp_path):
    folder = tmp_path / "results/pixel-10-api37-1a2b3c4d/tier1"
    (folder / "configuration").mkdir(parents=True)
    (folder / "preparation").mkdir()
    (folder / "benchmark").mkdir()
    (folder / "configuration/effective.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "providers": {
        "SunJCE": {"Mac": {"HmacSHA256": {"from": FROM}}}, "SUN": {"MessageDigest": {"SHA-256": {"from": {"testSet": "/s/tier1.yaml"}}}}}}))
    (folder / "configuration/report.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "skipped": [
        {"stage": "config", "provider": "BC", "type": "Mac", "name": "HmacSHA256", "code": "no_match", "reason": "nothing on this device matches the include"}]}))
    (folder / "preparation/prepared.yaml").write_text(yaml.safe_dump({"schemaVersion": 3, "cases": [
        {"id": "Mac_HmacSHA256_MAC_SunJCE_k256_i64_WARM_fixed", "from": FROM},
        {"id": "Mac_HmacSHA256_MAC_SunJCE_k256_i64_WARM_notFixed", "from": FROM}]}))
    (folder / "preparation/skipped.yaml").write_text(yaml.safe_dump({"schemaVersion": 2, "skipped": [
        {"stage": "preparation", "provider": "SUN", "type": "MessageDigest", "name": "SHA-256",
         "caseId": "MessageDigest_SHA-256_DIGEST_SUN_i64_WARM_fixed", "code": "unsupported_parameter", "reason": "x"}]}))
    (folder / "benchmark/benchmark.json").write_text(json.dumps({"cases": [
        {"id": "Mac_HmacSHA256_MAC_SunJCE_k256_i64_WARM_fixed", "metrics": {"timeNs": {"runs": [1.0, 2.0, 3.0]}}}]}))
    return folder


BASE = {"suite": "tier1", "device": "pixel-10-api37-1a2b3c4d", "target": "b"}
CASES = [
    {"id": "Mac_HmacSHA256_MAC_SunJCE_k256_i64_WARM_fixed", **BASE, "configured": True, "prepared": True, "skip": None, "runs": 3, "from": FROM},
    {"id": "Mac_HmacSHA256_MAC_SunJCE_k256_i64_WARM_notFixed", **BASE, "configured": True, "prepared": True, "skip": None, "runs": 0, "from": FROM},
    {"id": "MessageDigest_SHA-256_DIGEST_SUN_i64_WARM_fixed", **BASE, "configured": True, "prepared": False, "skip": "unsupported_parameter",
     "runs": 0, "from": {"testSet": "/s/tier1.yaml"}},
    {"id": None, "entry": "BC.Mac.HmacSHA256", **BASE, "configured": False, "prepared": False, "skip": "no_match", "runs": 0, "from": None}]


@pytest.mark.parametrize("rows, states, cases", [
    ([("b", "tier1", "finished", None, "unit")], ["finished"], CASES),
    ([("b", "tier1", "failed", "device_lost", "none")], ["failed"], []),
    ([("a", "-", "skipped", "invalid_order", None), ("b", "tier1", "finished", None, "unit")], ["skipped", "finished"], CASES),
], ids=["every-case-with-tier-device-state-runs-origin", "run-that-wrote-nothing-has-no-cases", "row-without-results-listed-alone"])
def test_written_index(rows, states, cases, tmp_path):
    folders = {"unit": unit(tmp_path), "none": tmp_path / "none", None: None}
    listed = [Row(*row[:4], *([str(folders[row[4]])] if row[4] else [])) for row in rows]
    written = yaml.safe_load(index.written("s", listed, tmp_path / "index.yaml").read_text())
    assert (written["schemaVersion"], written["session"]) == (1, "s")
    assert [r["state"] for r in written["runs"]] == states and written["cases"] == cases
