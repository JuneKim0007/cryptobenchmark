"""analyze.py and charts.py on one bench builder: the charts written, the values read back, the console lines."""
import json
import pathlib
from types import SimpleNamespace

import pytest
import yaml

import analyze
import charts
from cryptobench.shared.stats.descriptive import summarize

HERE = pathlib.Path(__file__).resolve().parent
FIXTURE, PREPARED = HERE / "fixture_benchmark.json", HERE / "fixture_prepared.yaml"
CALM = [100.0, 101.0, 99.0, 100.0, 100.0] * 10
NOISY = [100.0] * 47 + [160.0, 170.0, 180.0]
ALLOC = [3.0, 3.0, 3.0, 4.0, 5.0]
AUDITED = [100.5, 101.25, 99.75, 100.0, 100.5, 99.5] * 8 + [100.0, 100.0]


def case(cid, type_, algorithm, operation, key, size, runs=CALM, **metrics):
    return {"id": cid, "type": type_, "algorithm": algorithm, "provider": "P", "operation": operation, "keySize": key, "inputSize": size,
            "metrics": {"timeNs": {"runs": runs}, **metrics}}


def alloc(runs):
    return {"allocationCount": {"iterations": 1, "runs": runs}}


MIXED = [case("a64", "Cipher", "AES", "ENCRYPT", 128, 64), case("a1k", "Cipher", "AES", "ENCRYPT", 128, 1024, NOISY),
         case("b64", "Cipher", "ChaCha20", "ENCRYPT", None, 64), case("h64", "MessageDigest", "SHA-256", "DIGEST", None, 64),
         case("g", "KeyPairGenerator", "EC", "GENERATE-KEY-PAIR", None, None, NOISY)]
MIXED_GROUPS = {"a64": (1, "symmetric-cipher"), "a1k": (1, "symmetric-cipher"), "b64": (1, "symmetric-cipher"), "h64": (4, "hash"),
                "g": (9, "keygen-asymmetric")}
COUNT_GROUPS = {"a64": (1, "symmetric-cipher"), "b64": (1, "symmetric-cipher"), "h64": (4, "hash")}
TIME_ONLY = [case("a64", "Cipher", "AES", "ENCRYPT", 128, 64), case("h64", "MessageDigest", "SHA-256", "DIGEST", None, 64)]
WITH_ALLOC = [case("a64", "Cipher", "AES", "ENCRYPT", 128, 64, **alloc(ALLOC)), case("b64", "Cipher", "ChaCha20", "ENCRYPT", None, 64, **alloc([0.0] * 5)),
              case("h64", "MessageDigest", "SHA-256", "DIGEST", None, 64, **alloc(ALLOC))]
PAGE_FAULTS = [case("a64", "Cipher", "AES", "ENCRYPT", 128, 64, pageFaults={"runs": [1000.0, 1100.0, 900.0]})]
_TRUTH = summarize(AUDITED)
TRUTH = {"minimum": _TRUTH["min"], "maximum": _TRUTH["max"], "median": _TRUTH["median"], "coefficientOfVariation": _TRUTH["cov"]}


def audited(reported):
    block = {"runs": AUDITED, **({} if reported is None else {"reported": reported})}
    return [dict(case("c", "Mac", "HmacSHA256", "COMPUTE_MAC", None, 64, AUDITED), metrics={"timeNs": block})]


def with_energy(block):
    def change(document):
        document["cases"][0]["metrics"]["energyJ"] = block
    return change


def variant_twins(document):
    first = next(c for c in document["cases"] if c["type"] == "MessageDigest")
    document["cases"] = [dict(first, id=f"{first['id']}_{v}", variant=v) for v in ("fixed", "notFixed")]


# a bench: cases (or the fixture, optionally changed), its chart groups, effective.yaml (a callable takes the folder), and the script
CHARTS = {"cases": MIXED, "groups": MIXED_GROUPS, "effective": {"runId": "20261005T103349Z"}}
COUNT = {"groups": COUNT_GROUPS, "effective": {"runId": "r"}}
AUDIT = {"groups": {"c": (5, "mac")}, "effective": {"runId": "r"}}
RUN_LEVEL = {"fixture": True, "prepared": PREPARED, "script": "analyze"}
FIXTURE_ALONE = {"fixture": True, "script": "analyze"}


@pytest.fixture
def go(tmp_path, capsys):
    count = iter(range(100))

    def run(cases=None, groups=None, effective=None, fixture=None, prepared=None, script="charts"):
        folder = tmp_path / f"run{next(count)}"
        folder.mkdir()
        bench = folder / "benchmark.json"
        if fixture:
            document = json.loads(FIXTURE.read_text())
            if callable(fixture):
                fixture(document)
            bench.write_text(json.dumps(document))
        else:
            bench.write_text(json.dumps({"cases": cases}))
        if groups is not None:
            prepared = folder / "prepared.yaml"
            prepared.write_text(yaml.safe_dump({"cases": [{"id": i, "chartGroupId": g[0], "chartGroup": g[1]} for i, g in groups.items()]}))
        settings = ""
        if effective is not None:
            settings = folder / "effective.yaml"
            settings.write_text(yaml.safe_dump(effective(folder) if callable(effective) else effective))
        if script == "charts":
            root, written = charts.build(bench, prepared, settings, folder / "results")
            built, cfg = None, None
        else:
            root = folder / "out"
            built, cfg, written = analyze.build(bench, root, str(settings), str(prepared or ""))
        printed = capsys.readouterr()
        return SimpleNamespace(folder=folder, root=root, written=written, cases=built, cfg=cfg, bench=bench, printed=printed.out + printed.err,
                               text=lambda name: (root / name).read_text(), data=lambda name: json.loads((root / name).read_text()),
                               manifest=lambda: yaml.safe_load((root / "manifest.yaml").read_text()))
    return run


def names(out, has=""):
    return sorted(str(p.relative_to(out.root)) for p in out.written if has in p.name)


def by_id(rows):
    return {r["id"]: r for r in rows}


# id, the read (go builds and runs one bench), its value
WRITTEN = [
    ("charts-one-per-group-operation-and-size", lambda go: (lambda o: (names(o), o.root.relative_to(o.folder).as_posix()))(go(**CHARTS)),
     (["1-symmetric-cipher/iqr-bars_encrypt_input-1KiB.png", "1-symmetric-cipher/iqr-bars_encrypt_input-64B.png",
       "4-hash/iqr-bars_digest_input-64B.png", "9-keygen-asymmetric/iqr-bars_generate-key-pair_input-n-a.png"], "results/chart/20261005T103349Z")),
    ("charts-other-charts-named-bars-off-summary-kept",
     lambda go: (lambda o: (o.written, (o.root / "summary.md").is_file()))(go(**{**CHARTS, "effective": {"runId": "r1", "analysis": {"charts": ["stability"]}}})),
     ([], True)),
    ("charts-dir-overrides-the-root-and-names-the-run",
     lambda go: (lambda o: o.root.relative_to(o.folder).as_posix())(
         go(**{**CHARTS, "effective": lambda f: {"runId": "r2", "analysis": {"dir": str(f / "out" / "<run-id>")}}})), "out/r2"),
    ("charts-missing-from-prepared-is-group-zero",
     lambda go: (lambda o: (bool(o.written), all("0-unidentified" in str(p) for p in o.written)))(go(**{**CHARTS, "groups": {}})), (True, True)),
    ("count-time-only-writes-no-count-output",
     lambda go: (lambda o: ([p.name for p in sorted(o.written, key=lambda p: p.name)], "allocation" in o.text("summary.md"),
                            list(o.root.glob("chart-data-*.json")), "countMetrics" in o.manifest()))(go(cases=TIME_ONLY, **COUNT)),
     (["iqr-bars_digest_input-64B.png", "iqr-bars_encrypt_input-64B.png"], False, [], False)),
    ("count-allocation-bars-per-group-operation-and-size",
     lambda go: (lambda o: (names(o, "allocationCount"), sum("iqr-bars" in p.name for p in o.written)))(go(cases=WITH_ALLOC, **COUNT)),
     (["1-symmetric-cipher/allocationCount-bars_encrypt_input-64B.png", "4-hash/allocationCount-bars_digest_input-64B.png"], 2)),
    ("count-explicit-list-without-countBars-turns-them-off",
     lambda go: names(go(cases=WITH_ALLOC, **{**COUNT, "effective": {"runId": "r", "analysis": {"charts": ["iqrBars"]}}}), "allocationCount"), []),
    ("count-any-other-metric-under-its-own-name",
     lambda go: [p.name for p in go(cases=PAGE_FAULTS, **COUNT).written if "pageFaults" in p.name], ["pageFaults-bars_encrypt_input-64B.png"]),
    ("run-level-all-three-when-the-config-says-nothing", lambda go: names(go(**RUN_LEVEL)), ["latency.png", "stability.png", "throughput.png"]),
    ("run-level-only-the-named-charts",
     lambda go: names(go(**RUN_LEVEL, effective={"runId": "r", "analysis": {"charts": ["stability", "iqrBars"]}})), ["stability.png"]),
    ("run-level-an-empty-list-draws-none", lambda go: names(go(**RUN_LEVEL, effective={"runId": "r", "analysis": {"charts": []}})), []),
    ("run-level-allocation-vs-time-when-allocation-exists",
     lambda go: ("allocationCount-vs-time.png" in names(go(cases=WITH_ALLOC, groups=COUNT_GROUPS, script="analyze")),
                 "allocationCount-vs-time.png" in names(go(cases=TIME_ONLY[:1], groups=COUNT_GROUPS, script="analyze"))), (True, False)),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in WRITTEN])
def test_written(go, read, value):
    assert read(go) == value


def chart_data(o):
    data = by_id(o.data("chart-data.json"))
    return (data["a64"]["ns"]["n"], data["a64"]["noisy"], data["a1k"]["noisy"], data["a64"]["lead"], data["a1k"]["lead"])


def throughput(o):
    data = by_id(o.data("chart-data.json"))
    return (data["a64"]["unit"], round(data["a64"]["shown"]["median"] - 64 / 100.0 * 1000, 6), data["g"]["unit"], data["g"]["shown"]["median"] > 0)


def count_summary(o):
    text = o.text("summary.md")
    section = text.split("## allocationCount")[1]
    return ("## allocationCount: allocations per call (n = 5 runs per case)" in text, "| 5 | 3 | 3 | 5 | 3 3 3 4 5 |" in section,
            "iqr" in section.lower())


def count_data(o):
    rows, manifest = by_id(o.data("chart-data-allocationCount.json")), o.manifest()
    return (rows["a64"]["runs"], rows["b64"]["stats"]["median"], manifest["countMetrics"]["allocationCount"]["runsPerCase"], manifest["runsPerCase"])


def audit(o):
    found = o.manifest()["auditAgainstJetpack"]
    return (found["checked"], found["mismatches"])


def audit_difference(o):
    found = o.manifest()["auditAgainstJetpack"]
    # relative to the reported value
    return (found["mismatches"], round(found["maxRelativeDifference"]["cov"] - 0.01 / 1.01, 9),
            "disagree with the statistics androidx reported" in o.printed)


def cov_limit(go):
    calm = go(**RUN_LEVEL, effective={"runId": "r", "analysis": {"statistic": {"meanUpToCovPercent": 100}}})
    strict = go(**RUN_LEVEL, effective={"runId": "r", "analysis": {"statistic": {"meanUpToCovPercent": 0.0001}}})
    return (sum(c["noisy"] for c in calm.cases), sum(c["noisy"] for c in strict.cases) == len(strict.cases), strict.cfg["limit"])


def estimated(o):
    from chart_model import summarize_count
    first = json.loads(o.bench.read_text())["cases"][0]
    return ("energy_estimated: energyJ is estimated by manafa, not measured." in o.printed,
            o.text("summary.md").endswith("\nenergyJ is estimated by manafa, not measured.\n"),
            summarize_count(first, {}, "energyJ")["label"].endswith("(estimated)"))


def variant_rows(o):
    first = next(c for c in json.loads(FIXTURE.read_text())["cases"] if c["type"] == "MessageDigest")
    lines = [line for line in o.text("summary.md").splitlines() if line.startswith(f"| {first['algorithm']} ")]
    return [line.split(" | ")[1] for line in lines] == [f"{first['operation']} fixed", f"{first['operation']} notFixed"]


READ = [
    ("charts-data-carries-n-noisy-and-lead", lambda go: chart_data(go(**CHARTS)), (50, False, True, "mean", "median")),
    ("charts-summary-has-the-noisy-column", lambda go: "| noisy |" in go(**CHARTS).text("summary.md"), True),
    ("charts-manifest-runs-per-case-and-noisy", lambda go: (lambda m: (m["runsPerCase"], m["noisy"]))(go(**CHARTS).manifest()), ([50], 2)),
    ("charts-throughput-for-payload-groups-ms-otherwise", lambda go: throughput(go(**CHARTS)), ("MB/s", 0, "ms/op", True)),
    ("charts-a-config-limit-moves-the-noisy-line",
     lambda go: all(c["noisy"] for c in go(**{**CHARTS, "effective": {"runId": "r3", "analysis": {
         "statistic": {"headline": "auto", "meanUpToCovPercent": 0.0001}}}}).data("chart-data.json")), True),
    ("count-summary-states-n-and-range-without-iqr", lambda go: count_summary(go(cases=WITH_ALLOC, **COUNT)), (True, True, False)),
    ("count-data-and-manifest", lambda go: count_data(go(cases=WITH_ALLOC, **COUNT)), ([3.0, 3.0, 3.0, 4.0, 5.0], 0.0, [5], [50])),
    ("audit-equal-statistics-pass", lambda go: audit(go(cases=audited(TRUTH), **AUDIT)), (1, [])),
    ("audit-a-difference-is-named-in-manifest-and-log",
     lambda go: audit_difference(go(cases=audited(dict(TRUTH, coefficientOfVariation=TRUTH["coefficientOfVariation"] * 1.01)), **AUDIT)),
     (["c"], 0, True)),
    ("audit-nothing-reported-not-audited-not-failed", lambda go: audit(go(cases=audited(None), **AUDIT)), (0, [])),
    ("run-level-cov-limit-is-the-configured-one", cov_limit, (0, True, 0.0001)),
    ("run-level-statistics-are-the-shared-ones",
     lambda go: (lambda ns: round(ns["cov"] - ns["sd"] / ns["mean"], 7))(go(**RUN_LEVEL).cases[0]["ns"]), 0),
    ("energy-estimated-run-is-marked",
     lambda go: estimated(go(**{**FIXTURE_ALONE, "fixture": with_energy({"iterations": 9, "runs": [0.5], "source": "manafa", "kind": "estimated"})})),
     (True, True, True)),
    ("energy-measured-run-writes-the-table-it-always-wrote",
     lambda go: (lambda rails: ("estimated" in rails, rails == go(**FIXTURE_ALONE).text("summary.md")))(go(**{
         **FIXTURE_ALONE, "fixture": with_energy({"iterations": 9, "runs": [0.5], "source": "rails", "kind": "measured"})}).text("summary.md")),
     (False, True)),
    ("variants-each-on-its-own-summary-row", lambda go: variant_rows(go(**{**FIXTURE_ALONE, "fixture": variant_twins})), True),
    ("console-charts-missing-groups-said-out-loud",
     lambda go: "5 of 5 cases have no chartGroup" in go(**{**CHARTS, "groups": {}}).printed, True),
    ("console-run-level-cases-without-a-group-reported", lambda go: "without a chartGroup" in go(**FIXTURE_ALONE).printed, True),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in READ])
def test_read(go, read, value):
    assert read(go) == value
