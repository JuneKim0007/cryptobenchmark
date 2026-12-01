"""analyze.py and charts.py on one bench builder: the charts written, the values read back, the console lines."""
import difflib
import json
import pathlib
from types import SimpleNamespace

import pytest
import yaml

import analyze
import charts
from cryptobench.shared.stats.descriptive import summarize
from testkit.compare import Band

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
                               stdout=printed.out,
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
     lambda go: sorted({p.relative_to(o.root).parts[0] for o in [go(**{**CHARTS, "groups": {}})] for p in o.written}), ["0-unidentified"]),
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
     lambda go: (names(go(cases=WITH_ALLOC, groups=COUNT_GROUPS, script="analyze"), "-vs-time"),
                 names(go(cases=TIME_ONLY[:1], groups=COUNT_GROUPS, script="analyze"), "-vs-time")), (["allocationCount-vs-time.png"], [])),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in WRITTEN])
def test_written(go, read, value):
    assert read(go) == value


def chart_data(o):
    data = by_id(o.data("chart-data.json"))
    return (data["a64"]["ns"]["n"], data["a64"]["noisy"], data["a1k"]["noisy"], data["a64"]["lead"], data["a1k"]["lead"])


def throughput(o):
    data = by_id(o.data("chart-data.json"))
    return data["a64"]["unit"], data["a64"]["shown"]["median"], data["g"]["unit"], data["g"]["shown"]["median"]


def count_summary(o):
    text = o.text("summary.md")
    section = text.split("## allocationCount")[1]
    return ([line for line in text.splitlines() if line.startswith("## allocationCount")],
            [line for line in section.splitlines() if "| 3 3 3 4 5 |" in line], section.lower().count("iqr"))


def count_data(o):
    rows, manifest = by_id(o.data("chart-data-allocationCount.json")), o.manifest()
    return (rows["a64"]["runs"], rows["b64"]["stats"]["median"], manifest["countMetrics"]["allocationCount"]["runsPerCase"], manifest["runsPerCase"])


def audit(o):
    found = o.manifest()["auditAgainstJetpack"]
    return (found["checked"], found["mismatches"])


def said(o, words):
    """The stdout lines holding words."""
    return [line for line in o.stdout.splitlines() if words in line]


def audit_difference(o):
    found = o.manifest()["auditAgainstJetpack"]
    # relative to the reported value
    return found["mismatches"], found["maxRelativeDifference"]["cov"], said(o, "disagree with the statistics androidx reported")


def cov_limit(go):
    calm = go(**RUN_LEVEL, effective={"runId": "r", "analysis": {"statistic": {"meanUpToCovPercent": 100}}})
    strict = go(**RUN_LEVEL, effective={"runId": "r", "analysis": {"statistic": {"meanUpToCovPercent": 0.0001}}})
    return sum(c["noisy"] for c in calm.cases), sum(c["noisy"] for c in strict.cases), len(strict.cases), strict.cfg["limit"]


def estimated(o):
    from cryptobench.stages.analysis.charts.model import summarize_count
    first = json.loads(o.bench.read_text())["cases"][0]
    return ([line for line in o.printed.splitlines() if "energy_estimated" in line], o.text("summary.md").splitlines()[-1],
            summarize_count(first, {}, "energyJ")["label"])


def variant_rows(o):
    first = next(c for c in json.loads(FIXTURE.read_text())["cases"] if c["type"] == "MessageDigest")
    lines = [line for line in o.text("summary.md").splitlines() if line.startswith(f"| {first['algorithm']} ")]
    return [line.split(" | ")[1] for line in lines]


READ = [
    ("charts-data-carries-n-noisy-and-lead", lambda go: chart_data(go(**CHARTS)), (50, False, True, "mean", "median")),
    ("charts-summary-has-the-noisy-column", lambda go: [c.strip() for c in next(
        line for line in go(**CHARTS).text("summary.md").splitlines() if "| noisy |" in line).split("|")].count("noisy"), 1),
    ("charts-manifest-runs-per-case-and-noisy", lambda go: (lambda m: (m["runsPerCase"], m["noisy"]))(go(**CHARTS).manifest()), ([50], 2)),
    ("charts-throughput-for-payload-groups-ms-otherwise", lambda go: throughput(go(**CHARTS)), ("MB/s", pytest.approx(64 / 100.0 * 1000, abs=1e-6), "ms/op", Band(lo=1e-300))),
    ("charts-a-config-limit-moves-the-noisy-line",
     lambda go: [c["noisy"] for c in go(**{**CHARTS, "effective": {"runId": "r3", "analysis": {
         "statistic": {"headline": "auto", "meanUpToCovPercent": 0.0001}}}}).data("chart-data.json")], [True] * 5),
    ("count-summary-states-n-and-range-without-iqr", lambda go: count_summary(go(cases=WITH_ALLOC, **COUNT)),
     (["## allocationCount: allocations per call (n = 5 runs per case)"],
      ["| symmetric-cipher | AES (P) | ENCRYPT | 128 | 64B | 5 | 3 | 3 | 5 | 3 3 3 4 5 |", "| hash | SHA-256 (P) | DIGEST | - | 64B | 5 | 3 | 3 | 5 | 3 3 3 4 5 |"], 0)),
    ("count-data-and-manifest", lambda go: count_data(go(cases=WITH_ALLOC, **COUNT)), ([3.0, 3.0, 3.0, 4.0, 5.0], 0.0, [5], [50])),
    ("audit-equal-statistics-pass", lambda go: audit(go(cases=audited(TRUTH), **AUDIT)), (1, [])),
    ("audit-a-difference-is-named-in-manifest-and-log",
     lambda go: audit_difference(go(cases=audited(dict(TRUTH, coefficientOfVariation=TRUTH["coefficientOfVariation"] * 1.01)), **AUDIT)),
     (["c"], pytest.approx(0.01 / 1.01, abs=1e-9), ["notice: statistics_differ: 1 cases disagree with the statistics androidx reported for "
                                                    "the same runs (first: c); see auditAgainstJetpack in manifest.yaml"])),
    ("audit-nothing-reported-not-audited-not-failed", lambda go: audit(go(cases=audited(None), **AUDIT)), (0, [])),
    ("run-level-cov-limit-is-the-configured-one", cov_limit, (0, 17, 17, 0.0001)),
    ("run-level-statistics-are-the-shared-ones",
     lambda go: (lambda ns: round(ns["cov"] - ns["sd"] / ns["mean"], 7))(go(**RUN_LEVEL).cases[0]["ns"]), 0),
    ("energy-estimated-run-is-marked",
     lambda go: estimated(go(**{**FIXTURE_ALONE, "fixture": with_energy({"iterations": 9, "runs": [0.5], "source": "manafa", "kind": "estimated"})})),
     (["energy_estimated: energyJ is estimated by manafa, not measured."], "energyJ is estimated by manafa, not measured.", "energyJ (estimated)")),
    ("energy-measured-run-writes-the-table-it-always-wrote",
     lambda go: (lambda rails: (rails.count("estimated"), [d for d in difflib.unified_diff(go(**FIXTURE_ALONE).text("summary.md").splitlines(),
                                                                                           rails.splitlines(), lineterm="")]))(go(**{
         **FIXTURE_ALONE, "fixture": with_energy({"iterations": 9, "runs": [0.5], "source": "rails", "kind": "measured"})}).text("summary.md")),
     (0, [])),
    ("variants-each-on-its-own-summary-row", lambda go: variant_rows(go(**{**FIXTURE_ALONE, "fixture": variant_twins})), ["DIGEST fixed", "DIGEST notFixed"]),
]


@pytest.mark.parametrize("read, value", [pytest.param(read, value, id=name) for name, read, value in READ])
def test_read(go, read, value):
    assert read(go) == value


# id, the bench, the words, the stdout lines that hold them ({folder}: the run's folder); the old tests read stdout alone
CONSOLE = [
    ("charts-missing-groups-said-out-loud", {**CHARTS, "groups": {}}, "5 of 5 cases have no chartGroup", [
        "notice: chart_group_missing: 5 of 5 cases have no chartGroup in {folder}/prepared.yaml; they are drawn as group 0. Run preparation "
        "again: groups come from the service type, not from this script."]),
    ("run-level-cases-without-a-group-reported", FIXTURE_ALONE, "without a chartGroup", [
        "notice: chart_group_missing: cases without a chartGroup in no prepared.yaml are left off the group charts. Pass prepared.yaml, from a "
        "preparation run that writes chartGroup."]),
]


@pytest.mark.parametrize("bench, words, lines", [pytest.param(*row[1:], id=row[0]) for row in CONSOLE])
def test_console(go, bench, words, lines):
    out = go(**bench)
    assert said(out, words) == [line.format(folder=out.folder) for line in lines]
