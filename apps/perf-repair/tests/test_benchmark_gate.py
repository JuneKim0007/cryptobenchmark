"""The benchmark gate on the recorded results and the fake pipeline: the gap class of each used item, what a delta's run record may
differ in, the gate's delta runs and their anchors, the merge; a real device run is not exercised here."""
import json

import pytest
from helpers import TIMING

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
from testkit.files import yaml_file
from testkit.flows.perf_repair import GATE_FOLDER as FOLDER, GCM, GCM_SLOW, SHA, SHA_LOST, edit_yaml, gate, staged_copy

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


def lines_with(lines, *words):
    return any(all(w in line for w in words) for line in lines)


def lost_measured(device, coverage, merged, lines):
    manifest = read_yaml(RunTree(device).manifest)
    cases = {c["id"]: c for c in read_json(device / manifest["files"]["benchmark"])["cases"]}
    session = manifest["deltas"][0]["session"]
    doc = read_yaml(RunTree(device).log.benchmark_coverage)
    return (merged, coverage.items(), sorted(cases), cases["d_slow"]["session"] == session, "session" in cases["g_fast"],
            any(line.startswith("delta:     ") for line in lines), rows_of(device)["d_slow"].session == session,
            doc["attempts"], doc["deltas"][0]["added"], doc["totals"]["gaps"])


def stored_fingerprint(device):
    edit_yaml(RunTree(device).manifest, lambda m: m["runtime"].update(fingerprint="the-stored-build"))
    SNAP["manifest"] = RunTree(device).manifest.read_bytes()


def unchecked(device, coverage, merged, lines):
    config = Config("digest", None, 1024, None)
    rows = rows_of(device)
    return (merged, any(line.startswith("device gate: setup_unchecked:") and "no anchor" in line for line in lines),
            delta_of(device, "comparison"), read_yaml(RunTree(device).log.benchmark_coverage)["deltas"][0]["comparison"],
            lines_with(lines, "unchecked", "drifted, unchecked"), rows["d_slow"].drift,
            bool(cross_session([config], {config: rows["d_fast"]}, {config: rows["d_slow"]})))


SNAP = {}
CASES = ["d_fast", "d_slow", "g_fast", "g_slow"]

# id, the fake pipeline's knobs, the stored folder's edit, the used items, the policy, on a device, the raise, the read, its value
GATE = [
    ("a-lost-case-is-measured-once-merged-and-the-benchmark-keeps-its-rows", {"heal": True}, None, (GCM, SHA_LOST), GatePolicy(), True, None,
     lost_measured, (True, {GCM: MEASURED, SHA_LOST: MEASURED}, CASES, True, False, True, True, {"used": 1}, ["d_slow"], 0)),
    ("a-lost-case-lost-again-repeats-and-does-not-stop", {}, None, (SHA_LOST,), GatePolicy(), True, None,
     lambda d, c, m, lines: (m, c.items(), c.delta()), (True, {SHA_LOST: REPEATS}, ())),
    ("on-gap-stop-measures-nothing-and-lists-every-gap", {}, None, (SHA_LOST, KEYGEN), GatePolicy(on_gap="stop"), True, (Halt, None),
     lambda d, e, m, lines: (e.code, KEYGEN in e.detail and SHA_LOST in e.detail, "deltas" in read_yaml(RunTree(d).manifest)),
     ("not_benchmarked", True, False)),
    ("a-coded-gap-alone-starts-no-delta-and-does-not-stop", {}, None, (HMAC, RANDOM), GatePolicy(), True, None,
     lambda d, c, m, lines: (m, len(c.coded()), (d / "delta").exists()), (False, 2, False)),
    ("a-setup-that-differs-refuses-the-delta-naming-the-field-before-the-measuring-session", {"fingerprint": "another-build"},
     stored_fingerprint, (SHA_LOST,), GatePolicy(), True, (Halt, None),
     lambda d, e, m, lines: (e.code, "runtime.fingerprint" in e.detail, RunTree(d).manifest.read_bytes() == SNAP["manifest"],
                             "benchmark" in read_yaml(d / "delta/results" / RunTree(FOLDER).manifest)["files"]),
     ("setup_mismatch", True, True, False)),
    ("on-setup-mismatch-rerun-measures-the-whole-benchmark-with-the-gap-added", {"fingerprint": "another-build", "heal": True}, None,
     (SHA_LOST,), GatePolicy(on_mismatch="rerun"), True, None,
     lambda d, c, m, lines: (m, c.items(), lines_with(lines, "the whole benchmark"), read_yaml(RunTree(d).manifest)["runtime"]["fingerprint"],
                             delta_of(d, "rerun")),
     (True, {SHA_LOST: MEASURED}, True, "another-build", True)),
    ("another-device-connected-is-refused-before-the-delta", {"device_id": "another-device"}, None, (SHA_LOST,), GatePolicy(), True,
     (InputError, "device_id_changed"), lambda d, e, m, lines: (d / "delta").exists(), False),
    ("anchors-that-drift-mark-the-delta-setup-drift-and-its-estimates-are-not-sent", {"heal": True, "scale": 3}, None, (GCM, SHA, SHA_LOST),
     GatePolicy(), True, None,
     lambda d, c, m, lines: (m, lines_with(lines, "setup_drift", "d_fast"), rows_of(d)["d_slow"].drift, rows_of(d)["d_fast"].drift,
                             delta_of(d, "comparison")), (True, True, True, False, "setup_drift")),
    ("anchors-that-agree-leave-the-delta-undrifted", {"heal": True}, None, (SHA, SHA_LOST), GatePolicy(), True, None,
     lambda d, c, m, lines: (m, lines_with(lines, "setup_drift"), rows_of(d)["d_slow"].drift), (True, False, False)),
    ("a-delta-with-no-anchor-is-unchecked-and-says-why", {"heal": True, "select": True}, None, (SHA_LOST,), GatePolicy(), True, None,
     unchecked, (True, True, "unchecked", "unchecked", True, False, True)),
    ("anchors-whose-cases-the-overrides-changed-leave-the-delta-unchecked", {"heal": True, "rename_cases": True}, None, (SHA, SHA_LOST),
     GatePolicy(), True, None,
     lambda d, c, m, lines: (m, any(line.startswith("device gate: setup_unchecked:") and "overrides" in line for line in lines),
                             delta_of(d, "comparison")), (True, True, "unchecked")),
    ("a-delta-on-a-host-says-drift-is-unreliable-there", {"heal": True}, manifest_edit(lambda m: m.update(mode="host")), (SHA, SHA_LOST),
     GatePolicy(), False, None,
     lambda d, c, m, lines: any("drift is unreliable on a host" in line for line in lines if line.startswith("device gate (used): delta")), True),
]


@pytest.mark.parametrize("knobs, edit, items, policy, on_device, raises, read, value", [pytest.param(*row[1:], id=row[0]) for row in GATE])
def test_gate(device, fake_pipeline, knobs, edit, items, policy, on_device, raises, read, value):
    SNAP.clear()
    fake_pipeline(**knobs)
    if edit:
        edit(device)
    if raises:
        with pytest.raises(raises[0], match=raises[1]) as stopped:
            gate(device, *items, policy=policy, on_device=on_device)
        assert read(device, stopped.value, None, None) == value
    else:
        (coverage, merged), lines = gate(device, *items, policy=policy, on_device=on_device)
        assert read(device, coverage, merged, lines) == value


def test_the_estimate_ignores_a_delta_call_and_counts_the_whole_run(tmp_path):
    yaml_file(RunTree(tmp_path).log.pipeline / "a.log", "# bench\n$ pipeline --results /r\ntook:      prepare and measure in 80.0s\n"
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
