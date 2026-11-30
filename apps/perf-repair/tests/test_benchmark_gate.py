"""The benchmark gate on the recorded results and the fake pipeline: the gap class of each used item, what a delta's run record may
differ in, the gate's delta runs and their anchors, the merge; a real device run is not exercised here."""
import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from testkit.flows.perf_repair.names import FOLDER, GCM, GCM_SLOW, SHA, SHA_LOST, TIMING

from cryptobench.shared.document.document import read_json, read_yaml
from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.paths import MANIFEST, RunTree
from perfrepair import run_dir as rd
from perfrepair.device import delta_merge
from perfrepair.device.delta_estimate import seconds_per_case
from perfrepair.device.delta_merge import merge_delta
from perfrepair.device.gate import GatePolicy
from perfrepair.device.inbound import write_inbound
from perfrepair.device.measured_check import measured_check
from perfrepair.device.setup_fingerprint import case_setups, differing, run_changes
from perfrepair.dto.benchmark_coverage import LOST, MEASURED, NEVER_PLANNED, NO_OPERATION, PARTIAL, REFUSED, REPEATS
from perfrepair.dto.perf_mode import GENERIC_MODE
from perfrepair.result.configurations import Config, cross_session
from testkit.compare import Matches
from testkit.flows.perf_repair.gate import gate, staged_copy
from testkit.flows.perf_repair.steps import edit_yaml

HMAC, KEYGEN, RANDOM = "Mac|HmacSHA256|Slow", "KeyGenerator|HmacX|Fast", "SecureRandom|X|Fast"


def manifest_edit(change):
    return lambda folder: edit_yaml(RunTree(folder).manifest, change)


def plan_allocation(folder):
    edit_yaml(folder / "preparation/prepared.yaml", lambda doc: [c.update(metrics=["TIME", "ALLOCATION"]) for c in doc["cases"]])


# id, the stored folder's edit, the used items, the perf mode, the read of the coverage, its value
COVERAGE = [
    ("every-planned-key-with-enough-runs-is-measured", None, (GCM,), TIMING,
     lambda s: (s.items(), s.gaps, s.measured), ({GCM: MEASURED}, (), 1)),
    ("a-used-item-nothing-plans-is-never-planned", None, (KEYGEN,), TIMING, lambda s: s.items(), {KEYGEN: NEVER_PLANNED}),
    ("a-planned-case-without-rows-is-lost-once", None, (SHA_LOST,), TIMING,
     lambda s: (s.items(), s.gaps[0].case, s.gaps[0].action), ({SHA_LOST: LOST}, "d_slow", "delta")),
    ("a-lost-case-retried-repeats", manifest_edit(lambda m: m.update(retried=["d_slow"])), (SHA_LOST,), TIMING,
     lambda s: (s.items(), s.delta(), s.gaps[0].action), ({SHA_LOST: REPEATS}, (), "coded")),
    ("a-provider-refusal-from-the-run-log-is-coded-and-keeps-its-reason", None, (HMAC,), TIMING,
     lambda s: (s.items(), s.delta(), "BadKey" in s.gaps[0].reason), ({HMAC: REFUSED}, (), True)),
    ("a-metric-the-case-planned-and-lacks-is-partial", plan_allocation, (GCM_SLOW,), GENERIC_MODE,
     lambda s: (s.items(), s.gaps[0].metric, s.measured), ({GCM_SLOW: PARTIAL}, "allocationCount", 1)),
    ("an-operation-the-benchmarks-manifest-lacks", manifest_edit(lambda m: m.update(operations={"Cipher": ["ENCRYPT"]})), (SHA,), TIMING,
     lambda s: s.items(), {SHA: NO_OPERATION}),
    ("an-operation-the-benchmarks-manifest-lists", manifest_edit(lambda m: m.update(operations={"Cipher": ["ENCRYPT"]})), (GCM,), TIMING,
     lambda s: s.items(), {GCM: MEASURED}),
    ("a-type-with-no-harness-operation-is-coded-from-the-harness-list", None, (RANDOM,), TIMING,
     lambda s: (s.items(), s.delta(), s.gaps[0].reason.startswith("no_harness_operation")), ({RANDOM: NO_OPERATION}, (), True)),
]


@pytest.mark.parametrize("edit, items, perf, read, value", [pytest.param(*row[1:], id=row[0]) for row in COVERAGE])
def test_coverage(device, edit, items, perf, read, value):
    if edit:
        edit(device)
    assert read(measured_check(device, frozenset(items), perf)) == value


def record(change):
    return lambda folder: edit_yaml(RunTree(folder).manifest, lambda m: change(m["run"]))


def run_keys(**keys):
    return record(lambda r: r["run"].update(keys))


def no_record(folder):
    edit_yaml(RunTree(folder).manifest, lambda m: m.pop("run"))


# id, the stored record's edit, the delta's record's edit, narrowed, each line's field (or the whole line)
RUN_CHANGES = [
    ("run.harness.energy.capture", None, record(lambda r: r["run"].update(harness={"energy": {"capture": "measured"}})), False,
     ["run.harness.energy.capture"]),
    ("run.seed", None, run_keys(seed=9), False, ["run.seed"]),
    ("run.passes.timing.samples", None, run_keys(passes={"timing": {"samples": 3}}), False, ["run.passes.timing.samples"]),
    ("run.thermalGate.temperatureKeptCelsius", None, run_keys(thermalGate={"temperatureKeptCelsius": 9}), False,
     ["run.thermalGate.temperatureKeptCelsius"]),
    ("code.runner", None, record(lambda r: r["code"].update(runner="edited")), False, ["code.runner"]),
    ("code.timed", None, record(lambda r: r["code"].update(timed="edited")), False, ["code.timed"]),
    ("suppressErrors", None, record(lambda r: r.update(suppressErrors=["EMULATOR"])), False, ["suppressErrors"]),
    ("device.build.securityPatch", None, record(lambda r: r.update(device={"build": {"securityPatch": "2099-01-01"}})), False,
     ["device.build.securityPatch"]),
    ("a-delta-may-differ-in-selection", None, record(lambda r: r.update(selection="other")), False, []),
    ("a-delta-may-differ-in-order", None, record(lambda r: r.update(order={"scheme": "shuffled", "seed": 1})), False, []),
    ("a-delta-may-differ-in-checkout", None, record(lambda r: r.update(commit="other", clean=False)), False, []),
    ("a-delta-may-differ-in-a-not-data-run-key", run_keys(resumeBlockRuns=10, seed=0), run_keys(resumeBlockRuns=5, seed=0), False, []),
    ("but-not-in-a-data-one", run_keys(resumeBlockRuns=10, seed=0), run_keys(resumeBlockRuns=5, seed=9), False, ["run.seed"]),
    ("a-narrowed-delta-may-cut-the-stored-passes-and-variants",
     record(lambda r: r.update(run={"passes": {"timing": {"samples": 1}, "energy": {"samples": 1}}, "variants": ["fixed", "notFixed"]})),
     record(lambda r: r.update(run={"passes": {"timing": {"samples": 1}}, "variants": ["fixed"]})), True, []),
    ("an-unnarrowed-delta-may-not",
     record(lambda r: r.update(run={"passes": {"timing": {"samples": 1}, "energy": {"samples": 1}}, "variants": ["fixed", "notFixed"]})),
     record(lambda r: r.update(run={"passes": {"timing": {"samples": 1}}, "variants": ["fixed"]})), False,
     ["run.passes.energy.samples", "run.variants"]),
    ("a-stored-benchmark-without-a-run-record-is-a-mismatch", no_record, None, False, ["run: no run record stored; the benchmark is measured again"]),
]


@pytest.mark.parametrize("stored, delta, narrowed, named", [pytest.param(*row[1:], id=row[0]) for row in RUN_CHANGES])
def test_run_changes(device, tmp_path, stored, delta, narrowed, named):
    staged = staged_copy(device, tmp_path)
    for folder, edit in ((device, stored), (staged, delta)):
        if edit:
            edit(folder)
    found = run_changes(device, staged, narrowed)
    assert len(found) == len(named) and [line if " " in n else line.split(":")[0] for line, n in zip(found, named)] == named, found


def test_an_override_reaching_a_case_differs(device):
    stored = case_setups(device)
    edit_yaml(device / "preparation/prepared.yaml", lambda plan: plan["cases"][0].update(resolvedParameters={"tagBits": 96}))
    assert any("resolvedParameters" in line for line in differing(stored["g_fast"], case_setups(device)["g_fast"]))


def rows_of(folder):
    return {r.rowId: r for r in rd.load_rows(folder)}


def delta_of(folder, key):
    return read_yaml(RunTree(folder).manifest)["deltas"][0][key]


@dataclass
class Gated:
    """One gate run: the stored folder, the coverage and whether a delta merged (or the error it raised), its lines, the manifest before."""
    device: Path
    coverage: object = None
    merged: bool = None
    error: Exception = None
    lines: list = None
    before: bytes = None

    def said(self, *words):
        return [line for line in self.lines if all(w in line for w in words)]

    def manifest(self):
        return read_yaml(RunTree(self.device).manifest)


def lost_measured(g):
    manifest = g.manifest()
    cases = {c["id"]: c for c in read_json(g.device / manifest["files"]["benchmark"])["cases"]}
    session = manifest["deltas"][0]["session"]
    doc = read_yaml(RunTree(g.device).log.benchmark_coverage)
    return (g.merged, g.coverage.items(), sorted(cases), cases["d_slow"]["session"] == session and "the delta's", cases["g_fast"].get("session"),
            len([line for line in g.lines if line.startswith("delta:     ")]), rows_of(g.device)["d_slow"].session == session and "the delta's",
            doc["attempts"], doc["deltas"][0]["added"], doc["totals"]["gaps"])


def unchecked(g):
    config = Config("digest", None, 1024, None)
    rows = rows_of(g.device)
    return (g.merged, g.said("device gate: setup_unchecked:", "no anchor"), delta_of(g.device, "comparison"),
            read_yaml(RunTree(g.device).log.benchmark_coverage)["deltas"][0]["comparison"], g.said("drifted, unchecked"), rows["d_slow"].drift,
            cross_session([config], {config: rows["d_fast"]}, {config: rows["d_slow"]}))


def stored_fingerprint(device):
    edit_yaml(RunTree(device).manifest, lambda m: m["runtime"].update(fingerprint="the-stored-build"))


CASES = ["d_fast", "d_slow", "g_fast", "g_slow"]

# id, the fake pipeline's knobs, the stored folder's edit, the used items, the policy, on a device, the raise, the read of the Gated run, its value
GATE = [
    ("a-lost-case-is-measured-once-merged-and-the-benchmark-keeps-its-rows", {"heal": True}, None, (GCM, SHA_LOST), GatePolicy(), True, None,
     lost_measured, (True, {GCM: MEASURED, SHA_LOST: MEASURED}, CASES, "the delta's", None, 1, "the delta's", {"used": 1}, ["d_slow"], 0)),
    ("a-lost-case-lost-again-repeats-and-does-not-stop", {}, None, (SHA_LOST,), GatePolicy(), True, None,
     lambda g: (g.merged, g.coverage.items(), g.coverage.delta()), (True, {SHA_LOST: REPEATS}, ())),
    ("on-gap-stop-measures-nothing-and-lists-every-gap", {}, None, (SHA_LOST, KEYGEN), GatePolicy(on_gap="stop"), True, (Halt, None),
     lambda g: (g.error.code, g.error.detail, "deltas" in g.manifest()), ("not_benchmarked", "2 gaps and device.benchmark.onGap is stop: KeyGenerator|HmacX|Fast * * kNone iNone *: never_planned (not_in_plan: the "
                         "selection never planned it); MessageDigest|SHA-256|Slow * * kNone iNone timeNs: lost (no_samples: prepared, but absent from "
                         "benchmark.json (refused before the timer, or the run died))", False)),
    ("a-coded-gap-alone-starts-no-delta-and-does-not-stop", {}, None, (HMAC, RANDOM), GatePolicy(), True, None,
     lambda g: (g.merged, len(g.coverage.coded()), (g.device / "delta").exists()), (False, 2, False)),
    ("a-setup-that-differs-refuses-the-delta-naming-the-field-before-the-measuring-session", {"fingerprint": "another-build"},
     stored_fingerprint, (SHA_LOST,), GatePolicy(), True, (Halt, None),
     lambda g: (g.error.code, g.error.detail, RunTree(g.device).manifest.read_bytes(),
                sorted(read_yaml(g.device / "delta/results" / RunTree(FOLDER).manifest)["files"])),
     lambda g: ("setup_mismatch", "the delta was measured under another setup, nothing merged: runtime.fingerprint: 'the-stored-build' stored, "
                                   "'another-build' now", g.before, ["effective", "inventory", "probe", "trial"])),
    ("on-setup-mismatch-rerun-measures-the-whole-benchmark-with-the-gap-added", {"fingerprint": "another-build", "heal": True}, None,
     (SHA_LOST,), GatePolicy(on_mismatch="rerun"), True, None,
     lambda g: (g.merged, g.coverage.items(), g.said("the whole benchmark"), g.manifest()["runtime"]["fingerprint"], delta_of(g.device, "rerun")),
     (True, {SHA_LOST: MEASURED}, ["device gate: setup_rerun: runtime.fingerprint: None stored, 'another-build' now; "
                                      "device.benchmark.onSetupMismatch rerun: the whole benchmark is measured again"], "another-build", True)),
    ("another-device-connected-is-refused-before-the-delta", {"device_id": "another-device"}, None, (SHA_LOST,), GatePolicy(), True,
     (InputError, "device_id_changed"), lambda g: (g.device / "delta").exists(), False),
    ("anchors-that-drift-mark-the-delta-setup-drift-and-its-estimates-are-not-sent", {"heal": True, "scale": 3}, None, (GCM, SHA, SHA_LOST),
     GatePolicy(), True, None,
     lambda g: (g.merged, g.said("setup_drift", "d_fast"), rows_of(g.device)["d_slow"].drift, rows_of(g.device)["d_fast"].drift,
                delta_of(g.device, "comparison")), (True, ["device gate: setup_drift: d_fast: timeNs ratio 9.000, pImprove 0.0"], True, False, "setup_drift")),
    ("anchors-that-agree-leave-the-delta-undrifted", {"heal": True}, None, (SHA, SHA_LOST), GatePolicy(), True, None,
     lambda g: (g.merged, g.said("setup_drift"), rows_of(g.device)["d_slow"].drift), (True, [], False)),
    ("a-delta-with-no-anchor-is-unchecked-and-says-why", {"heal": True, "select": True}, None, (SHA_LOST,), GatePolicy(), True, None,
     unchecked, (True, [Matches(r"device gate: setup_unchecked: delta \S+-used: its gaps have no anchor, so nothing says its session agrees with "
                                "the stored one; its estimates carry cross_session")], "unchecked", "unchecked",
                 [Matches(r"device gate \(used\): delta \S+-used: 1 cases added, 0 anchor cases, 0 drifted, unchecked; 1 of 1 used items measured")],
                 False, True)),
    ("anchors-whose-cases-the-overrides-changed-leave-the-delta-unchecked", {"heal": True, "rename_cases": True}, None, (SHA, SHA_LOST),
     GatePolicy(), True, None, lambda g: (g.merged, g.said("device gate: setup_unchecked:", "overrides"), delta_of(g.device, "comparison")),
     (True, [Matches(r"device gate: setup_unchecked: delta \S+-used: the overrides leave its anchors no case shared with the stored run, so "
                     "nothing says its session agrees with the stored one; its estimates carry cross_session")], "unchecked")),
    ("a-delta-on-a-host-says-drift-is-unreliable-there", {"heal": True}, manifest_edit(lambda m: m.update(mode="host")), (SHA, SHA_LOST),
     GatePolicy(), False, None, lambda g: [line for line in g.said("drift is unreliable on a host") if line.startswith("device gate (used): delta")],
     [Matches(r"device gate \(used\): delta \S+-used: 1 cases added, 3 anchor cases, 0 drifted, checked \(drift is unreliable on a host: its "
              r"clocks are not locked\); 2 of 2 used items measured")]),
]


@pytest.mark.parametrize("knobs, edit, items, policy, on_device, raises, read, value", [pytest.param(*row[1:], id=row[0]) for row in GATE])
def test_gate(device, fake_pipeline, knobs, edit, items, policy, on_device, raises, read, value):
    fake_pipeline(**knobs)
    if edit:
        edit(device)
    g = Gated(device, before=RunTree(device).manifest.read_bytes())
    if raises:
        with pytest.raises(raises[0], match=raises[1]) as stopped:
            gate(device, *items, policy=policy, on_device=on_device)
        g.error = stopped.value
    else:
        (g.coverage, g.merged), g.lines = gate(device, *items, policy=policy, on_device=on_device)
    assert read(g) == (value(g) if callable(value) else value)


def test_the_estimate_ignores_a_delta_call_and_counts_the_whole_run(tmp_path):
    logs = RunTree(tmp_path).log.pipeline
    logs.mkdir(parents=True)
    (logs / "a.log").write_text("# bench\n$ pipeline --results /r\ntook:      prepare and measure in 80.0s\n"
                                "# bench\n$ pipeline --results /r/d/delta/results\ntook:      prepare and measure in 2.0s\n")
    assert seconds_per_case(tmp_path, 40) == 2.0


def dies_at_the_switch(results, document):
    raise KeyboardInterrupt


# id, the ids the merge adds, the switch patched, the raise, the stored folder's rows after it (a subset or none of them)
MERGES = [
    ("a-merge-refuses-an-id-the-benchmark-holds", {"g_fast"}, None, (InputError, "merge_refused"), None),
    ("an-interrupted-merge-leaves-the-stored-benchmark-whole", {"added"}, dies_at_the_switch, (KeyboardInterrupt, None), set()),
    ("a-merge-adds-only-and-the-folder-reads-back", {"added"}, None, None, {"g_fast", "added"}),
]


@pytest.mark.parametrize("ids, switch, raises, rows", [pytest.param(*row[1:], id=row[0]) for row in MERGES])
def test_merge(device, tmp_path, monkeypatch, ids, switch, raises, rows):
    before = {name: (device / name).read_bytes() for name in (MANIFEST, "benchmark/benchmark.json", "preparation/prepared.yaml")}
    staged = staged_copy(device, tmp_path)
    if switch:
        monkeypatch.setattr(delta_merge, "write_manifest", switch)
    if raises:
        with pytest.raises(raises[0], match=raises[1]):
            merge_delta(device, staged, ids, "s", "checked")
        assert {name: (device / name).read_bytes() for name in before} == before
    else:
        assert merge_delta(device, staged, ids, "s", "checked").added == tuple(sorted(ids))
    if rows is not None:
        write_inbound(device)
        found = set(rows_of(device))
        assert rows <= found if rows else "added" not in found
