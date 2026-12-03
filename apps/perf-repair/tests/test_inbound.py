import json
from pathlib import Path

import pytest

from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.paths import RunTree
from perfrepair.data_handler.inbound import Probe, build_run_log, comparability, read_prepared, read_results, summarise
from cryptobench.shared.results.manifest import manifest_file, read_manifest
from perfrepair.data_handler.inbound.__main__ import main
from perfrepair.data_handler.inbound.run_log import (
    NO_SAMPLES,
    normalise_reason,
)
from perfrepair.data_handler.inbound.results import ended_throttled, thermal_of
from perfrepair.dto import Measurements
from perfrepair.validation.rows import validate_rows
from helpers import row
from testkit.flows.perf_repair.recorded import with_results
from dataclasses import replace

F = Path(__file__).parent / "fixtures"
MANIFEST = F / "results" / "test-api36-00000000" / "manifest.yaml"


@pytest.fixture
def run():
    manifest, base = read_manifest(MANIFEST)
    return manifest, base, (lambda key: manifest_file(manifest, base, key))


@pytest.fixture
def prepared(run):
    return read_prepared(run[2]("prepared"))


@pytest.fixture
def results(run, prepared):
    return read_results(run[2]("benchmark"), prepared)[:2]


@pytest.fixture
def log(run, results, prepared):
    return build_run_log(results[0], prepared, run[2]("skipped"), run[2]("inventory"))


def test_manifest_paths_resolve_against_its_own_directory(run):
    manifest, base, path = run
    assert base == MANIFEST.parent.resolve()
    assert path("benchmark") == (MANIFEST.parent / "benchmark" / "benchmark.json").resolve()
    assert path("processes") is None
    assert [p.name for p in manifest.providers] == ["Fast", "Slow"]


def test_summary_statistics():
    s = summarise([[1, 2, 3, 4, 5]], "x")
    assert (s.median, s.p25, s.p75, s.n) == (3, 2, 4, 5)
    with pytest.raises(ValueError):
        summarise([[1, float("nan")]], "x")


def test_rows_join_phase_and_key_kind_from_prepared(results):
    rows, _ = results
    assert {r.rowId: (r.phase, r.keyKind) for r in rows} == {
        "g_fast": ("WARM", "secret"), "g_slow": ("WARM", "secret"), "d_fast": ("WARM", "none")}


def test_measurements_are_keyed_by_row_and_kept_apart_from_rows(results):
    rows, measurements = results
    assert set(measurements) == {r.rowId for r in rows}
    assert measurements["g_fast"]["timeNs"].median == 100
    assert measurements["g_fast"]["allocationCount"].median == 3
    assert "allocationCount" not in measurements["g_slow"]


def test_rows_of_an_older_schema_are_unreadable_so_the_device_stage_reruns_inbound(tmp_path):
    from perfrepair import run_dir as rd
    (RunTree(tmp_path).rows).write_text(json.dumps({"schemaVersion": 1, "rows": []}))
    with pytest.raises(ValueError, match="^unsupported_schema_version: rows.json: 1, this build reads 2$"):
        rd.load_rows(tmp_path)


def test_comparability_from_runtime_and_process_count(run):
    notes = comparability(run[0].runtime, 1)
    assert any(n.startswith("cpu_not_locked") for n in notes)
    assert any(n.startswith("single_process") for n in notes)
    assert not any(n.startswith("single_process") for n in comparability({"cpuLocked": "true"}, 3))


def test_a_reason_loses_identity_hashes_and_extra_whitespace():
    assert normalise_reason("Key: Spec@9b4f8de3\n  more") == "Key: Spec@… more"


def test_run_log_folds_identical_records(log):
    entries, raw = log
    assert raw == 3 + 1 + 3 + 1
    by = {(e.status, e.provider, e.type, e.reason): e for e in entries.entries}
    dry = by[("skipped", "Slow", "Mac", "dry_run_failed: BadKey: size 24")]
    assert dry.occurrences == 2 and dry.stage == "preparation"
    assert dry.rowIds == ("Mac_HmacSHA256_MAC_Slow_i1024_WARM_p0a1b2c3d", "Mac_HmacSHA256_MAC_Slow_i64_WARM_p0a1b2c3d")
    assert by[("skipped", "Slow", "Mac", "input_preparation_failed: no IV")].occurrences == 1
    assert by[("not_runnable", "Slow", "Mac", "BadKey: only store keys. Key: Spec@…")].stage == "trial"
    assert by[("unmeasured", "Slow", "MessageDigest", NO_SAMPLES)].rowIds == ("d_slow",)
    measured = [e for e in entries.entries if e.status == "measured"]
    assert sorted((e.provider, e.algorithm, e.occurrences) for e in measured) == [
        ("Fast", "AES/GCM/NoPadding", 1), ("Fast", "SHA-256", 1), ("Slow", "AES/GCM/NoPadding", 1)]
    assert sum(e.occurrences for e in entries.entries) == raw


def test_a_generator_service_gives_the_key_kind_it_makes():
    from cryptobench.shared.catalogue.names import Names
    probe = Probe({"schemaVersion": 1, "providers": [{"name": "P", "services": [
        {"type": "KeyGenerator", "algorithm": "KS", "aliases": ["ks-alias"]}, {"type": "KeyPairGenerator", "algorithm": "KP"}]}]})
    kind = probe.generator_kind(probe.names(Names.load()))
    assert (kind("ks-alias"), kind("KP"), kind("other")) == ("secret", "pair", None)


def test_command_writes_the_run_directory(tmp_path):
    assert main(["--device-results", str(with_results(tmp_path))]) == 0
    docs = {n: json.loads((tmp_path / f"{n}.json").read_text()) for n in ("rows", "measurements", "run_log")}
    assert len(docs["rows"]["rows"]) == 3
    assert docs["measurements"]["measurements"]["g_fast"]["timeNs"]["median"] == 100
    assert not (tmp_path / "sites.json").exists()


def test_thermal_blocks_join_measurements_and_only_ended_throttled_cases_are_named():
    hot = {"start": {"BIG": 40.0}, "end": {"BIG": 50.0}, "startStatus": 0, "endStatus": 2}
    cool = {**hot, "endStatus": 0}
    cases = [{"id": "a", "thermal": hot, "thermalThrottleSleepSeconds": 90}, {"id": "b", "thermal": cool}, {"id": "c"}]
    thermal = thermal_of(cases)
    assert thermal == {"a": {"thermal": hot, "thermalThrottleSleepSeconds": 90}, "b": {"thermal": cool}}
    assert ended_throttled(thermal) == ["a"]
    kept = Measurements({}, [], {}, thermal)
    assert Measurements.from_json(kept.to_json()).thermal == thermal and "thermal" not in Measurements({}, []).to_json()


def manifest_at(tmp_path, text):
    (tmp_path / "manifest.yaml").write_text(text)
    return read_manifest(tmp_path / "manifest.yaml")


def listed_but_missing(tmp_path):
    manifest, base = manifest_at(tmp_path, "schemaVersion: 1\nmode: host\ndeviceId: d\nruntime: {}\nproviders: []\n"
                                           "files: {benchmark: benchmark/benchmark.json}\n")
    return manifest_file(manifest, base, "benchmark")


def runs_no_summary_can_be_made_of(tmp_path):
    case = {"id": "c", "type": "T", "algorithm": "A", "provider": "P", "operation": "OP", "metrics": {"timeNs": {"runs": [float("nan")]}}}
    (tmp_path / "benchmark.json").write_text(json.dumps({"cases": [case]}))
    return read_results(tmp_path / "benchmark.json")


# id, the read, the refusal (type, pattern)
MANIFEST_REFUSED = [
    ("a-listed-file-that-is-missing", listed_but_missing, (InputError, r"^missing_file: .*benchmark\.json \(manifest files\.benchmark\)$")),
    ("a-manifest-from-before-device-ids-is-one-coded-line", lambda t: manifest_at(t, "schemaVersion: 1\nmode: host\nfiles: {}\n"),
     (ValueError, r"^manifest_without_device_id; rerun the benchmark$")),
    ("another-schema-version", lambda t: manifest_at(t, "schemaVersion: 2\nmode: host\n"), (ValueError, "^unsupported_schema_version: ")),
    ("runs-no-summary-can-be-made-of", runs_no_summary_can_be_made_of, (InputError, r"^artifact_invalid: .+/benchmark\.json: c\.timeNs: cannot summarise runs \[\[nan\]\]$")),
]


@pytest.mark.parametrize("read, refusal", [pytest.param(*row[1:], id=row[0]) for row in MANIFEST_REFUSED])
def test_manifest_refused(tmp_path, read, refusal):
    with pytest.raises(refusal[0], match=refusal[1]):
        read(tmp_path)


def given_variants(tmp_path, run, prepared, variants):
    doc = json.loads(run[2]("benchmark").read_text())
    for n, variant in variants.items():
        doc["cases"][n]["variant"] = variant
    path = tmp_path / "benchmark.json"
    path.write_text(json.dumps(doc))
    return read_results(path, prepared)[0]


def test_a_case_carries_its_given_variant(tmp_path, run, prepared):
    assert {r.rowId: r.variant for r in given_variants(tmp_path, run, prepared, {0: "fixed"})} == {
        "g_fast": "fixed", "g_slow": "notFixed", "d_fast": "notFixed"}


# id, the rows (given tmp_path, run, prepared), the validator's problems
ROWS_REFUSED = [
    ("a-variant-outside-the-two", lambda t, r, p: [replace(row("a", "P1"), variant="warm")], ["a: variant 'warm' is not one of ('fixed', 'notFixed')"]),
    ("a-boolean-key-size", lambda t, r, p: [replace(row("a", "P1"), keySize=True)], ["a: keySize True is not a positive integer"]),
    ("no-variant", lambda t, r, p: [row("a", "P", variant=None)], ["a: variant None is not one of ('fixed', 'notFixed')"]),
    ("a-case-whose-variant-is-null", lambda t, r, p: given_variants(t, r, p, {1: None}), ["g_slow: variant None is not one of ('fixed', 'notFixed')"]),
]


@pytest.mark.parametrize("rows, problems", [pytest.param(*row_[1:], id=row_[0]) for row_ in ROWS_REFUSED])
def test_rows_refused(tmp_path, run, prepared, rows, problems):
    assert validate_rows(rows(tmp_path, run, prepared)) == problems


AES_CBC = {"attributes": {"SupportedModes": ["CBC"], "SupportedPaddings": ["PKCS5PADDING"]}}
AES_JCA = {"attributes": {"SupportedModes": ["CBC", "ECB"], "SupportedPaddings": ["NoPadding", "PKCS5Padding"]}}


def probed(*services):
    return Probe({"schemaVersion": 1, "providers": [
        {"name": p, "services": [{"type": t, "algorithm": a, **extra}]} for p, t, a, extra in services]}).index


DECLARED = probed(("P", "Cipher", "AES", AES_CBC), ("Q", "Cipher", "AES", {}))
JCA = probed(("P", "Cipher", "AES", AES_JCA), ("P", "Cipher", "DES", {}), ("P", "Cipher", "AES/GCM/NoPadding", {}))

# id, the probe index (None: the recorded one), provider, type, the name a site uses, the registered name it lands on
REGISTERED = [
    ("an-alias-in-another-case", None, "Fast", "MessageDigest", "sha256", "SHA-256"),
    ("an-unregistered-service", None, "Fast", "Mac", "HmacSHA256", None),
    ("the-spelling-the-trial-composes-from-what-the-provider-declares", DECLARED, "P", "Cipher", "AES/CBC/PKCS5Padding", "AES/CBC/PKCS5PADDING"),
    ("no-declared-spelling-keeps-the-sites", DECLARED, "Q", "Cipher", "AES/CBC/PKCS5Padding", "AES/CBC/PKCS5Padding"),
    ("through-the-base-service-like-jca", JCA, "P", "Cipher", "AES/CBC/PKCS5PADDING", "AES/CBC/PKCS5Padding"),
    ("a-registered-transformation-in-another-case", JCA, "P", "Cipher", "aes/gcm/nopadding", "AES/GCM/NoPadding"),
    ("a-base-without-attributes-takes-any-mode", JCA, "P", "Cipher", "DES/CBC/PKCS5Padding", "DES/CBC/PKCS5Padding"),
    ("a-mode-the-base-does-not-declare", JCA, "P", "Cipher", "AES/OFB/NoPadding", None),
    ("a-padding-the-base-does-not-declare", JCA, "P", "Cipher", "AES/CBC/PKCS7Padding", None),
    ("another-type", JCA, "P", "Mac", "AES/CBC/NoPadding", None),
]


@pytest.mark.parametrize("index, provider, type_, name, registered", [pytest.param(*row_[1:], id=row_[0]) for row_ in REGISTERED])
def test_registered(run, index, provider, type_, name, registered):
    found = index or Probe.load(run[2]("probe")).index
    assert found.registered(provider, type_, name) == registered


def without_time(doc):
    del doc["cases"][0]["metrics"]["timeNs"]


def secure(doc):
    doc["cases"][0]["variant"] = "secure"


# id, the benchmark's change, perfrepair.yaml, the exit, the run log's rowIds under the code, the code
def skipped_results(tmp_path, change, settings):
    device = with_results(tmp_path / "d")
    path = device / "benchmark" / "benchmark.json"
    doc = json.loads(path.read_text())
    change(doc)
    path.write_text(json.dumps(doc))
    (tmp_path / "perfrepair.yaml").write_text(settings)
    return device, main(["--device-results", str(device), "--perfrepair-config", str(tmp_path / "perfrepair.yaml")])


KEPT = ["d_fast", "g_slow"]


# id, the results' change -> the rows logged under its reason, the rows and measurements kept, status.log's lines naming it
@pytest.mark.parametrize("change, reason, value", [
    pytest.param(without_time, "no_required_metric", ([["g_fast"]], KEPT, KEPT, [
        "no_required_metric inbound results: skip: 1 cases of benchmark.json have no runs of a required metric: g_fast; next: the case has no "
        "required metric runs; check the benchmark transcript"]), id="a-case-without-a-required-metric-is-skipped-counted-and-named"),
    pytest.param(secure, "variant_unrepaired", ([["g_fast"]], KEPT, KEPT, [
        "variant_unrepaired inbound results: skip: 1 cases measure ['secure'], a path no call site pattern maps to: g_fast; next: the case "
        "measures a path no call site pattern maps to; its numbers stay in benchmark.json, perf-repair leaves it out"]), id="a-secure-row-is-left-out-as-variant-unrepaired-and-named"),
])
def test_skipped(tmp_path, change, reason, value):
    device, code = skipped_results(tmp_path, change, "")
    entries = json.loads((device / "run_log.json").read_text())["entries"]
    assert (code, [e["rowIds"] for e in entries if (e["reason"] or "").startswith(f"{reason}:")],
            sorted(r["rowId"] for r in json.loads((device / "rows.json").read_text())["rows"]),
            sorted(json.loads((device / "measurements.json").read_text())["measurements"]),
            [line for line in (device / "log" / "status.log").read_text().splitlines() if reason in line]) == (0, *value)


@pytest.mark.parametrize("change, code", [
    pytest.param(without_time, "no_required_metric", id="stops-no-required-metric-stop-refuses-before-writing"),
    pytest.param(secure, "variant_unrepaired", id="stops-variant-unrepaired-stop-refuses-before-writing"),
])
def test_skipped_stop_refuses_before_writing(tmp_path, change, code):
    device, exit_code = skipped_results(tmp_path, change, f"stops: {{{code}: stop}}\n")
    assert (exit_code, (device / "rows.json").exists()) == (1, False)
