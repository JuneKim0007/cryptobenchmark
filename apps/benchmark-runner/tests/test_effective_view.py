"""effective_view: what a run reads off effective.yaml (and the defaults Kotlin writes), and the hand-edited or missing values it refuses by
code and path; the integer limits both languages refuse are tests/contracts/documents/run-limits.yaml."""
import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.settings import defaults, effective_view, energy_capture
from cryptobench.shared.settings.effective_view import AnalysisView, GateView, RunView
from cryptobench.shared.stop.exit_line import exit_line
from cryptobench.stages.measurement.session import passes, warmup

GATED = {"run": {"thermalGate": {"temperatureKeptCelsius": 36.0}, "caseCooldownSeconds": 0,
                 "passes": {"timing": {"samples": 3, "betweenSamples": "gcAndFinalizers"},
                            "energy": {"samples": 2, "minWindowSeconds": 5, "betweenSamples": "none", "thermalGate": {"temperatureKeptCelsius": 35.0},
                                       "caseCooldownSeconds": 5}}}}
PASS_GATED = {"run": {k: v for k, v in GATED["run"].items() if k != "thermalGate"}}
HOST = {"run": {"caseCooldownSeconds": 0, "launchRetries": 4, "energyIdleSeconds": 120, "orderSeed": 1, "warmup": {"iterations": 10, "jobs": [], "cases": 5},
                "processRepetitions": 3, "harness": {"profiling": "none"}}}
NESTED = {"providers": {"BC": {"Cipher": {"AES": {"keySizes": [128]}, "AES@g": {}}, "Mac": {"HmacSHA256": {}}}}}


def joined(t):
    (t / "effective.yaml").write_text("run: {processRepetitions: 3}\nproviders: {P: {Cipher: {AES: {}, DES: {}}}}\n")
    (t / "report.yaml").write_text("schemaVersion: 2\nwarnings: [typo]\nskipped: [{stage: config, code: no_match}]\n")
    view = effective_view.read(t / "effective.yaml")
    return view["warnings"], view["skipped"], effective_view.entry_count(view["document"]), RunView(view["document"]).process_repetitions


def pass_views(document):
    return {p.name: (p.gate, p.cooldown) for p in passes.pass_views(RunView({"run": {**document["run"], "metrics": ["TIME"]}}), {"measured"})}


def warmup_without(key):
    return lambda: warmup.settings({"run": {"warmup": {k: v for k, v in {"iterations": 1, "jobs": [], "cases": 3}.items() if k != key}}})


# id, the read, its value
READS = [
    ("report-joined", lambda t: joined(t), (["typo"], [{"stage": "config", "code": "no_match"}], 2, 3)),
    ("metrics-read", lambda _t: RunView({"run": {"metrics": ["TIME", "ALLOCATION"]}}).metrics, ["TIME", "ALLOCATION"]),
    ("resume-block-runs-read", lambda _t: RunView({"run": {"resumeBlockRuns": 10}}).resume_block_runs, 10),
    ("energy-idle-read", lambda _t: RunView({"run": {"energyIdleSeconds": 120}}).energy_idle_seconds, 120),
    ("order-seed-negative-read", lambda _t: RunView({"run": {"orderSeed": -3}}).order_seed, -3),
    ("empty-warmup-jobs", lambda _t: warmup.settings({"run": {"warmup": {"iterations": 0, "jobs": [], "cases": 3}}}), (0, [], 3)),
    ("gate-kept", lambda _t: GateView({"run": {"thermalGate": {"temperatureKeptCelsius": 36.0}}}).kept, 36.0),
    ("gate-scoped-per-pass", lambda _t: tuple(effective_view.scoped(GATED, name, "thermalGate") for name in ("timing", "energy", None)),
     ("run.thermalGate", "run.passes.energy.thermalGate", "run.thermalGate")),
    ("cooldown-scoped", lambda _t: effective_view.scoped(GATED, "energy", "caseCooldownSeconds"), "run.passes.energy.caseCooldownSeconds"),
    ("gate-scopes", lambda _t: effective_view.gate_scopes(GATED), ["run.thermalGate", "run.passes.energy.thermalGate"]),
    ("gate-views", lambda _t: (GateView(GATED).kept, GateView(GATED, "run.passes.energy.thermalGate").kept), (36.0, 35.0)),
    ("gate-scopes-pass-only", lambda _t: effective_view.gate_scopes(PASS_GATED), ["run.passes.energy.thermalGate"]),
    ("pass-views-own-gate-and-cooldown", lambda _t: pass_views(PASS_GATED), {"timing": ("run.thermalGate", 0), "energy": ("run.passes.energy.thermalGate", 5)}),
    ("analysis-defaults", lambda _t: (AnalysisView({}).headline, AnalysisView({}).units), ("auto", {"latency": "ms", "throughput": "MB/s"})),
    ("analysis-written", lambda _t: AnalysisView({"analysis": {"units": {"latency": "us"}}}).units, {"latency": "us"}),
    ("ignored-on-host", lambda _t: effective_view.ignored_on_host(HOST), ["run.launchRetries", "run.warmup.cases", "run.harness.profiling"]),
    ("ignored-on-host-idle", lambda _t: "run.energyIdleSeconds" in effective_view.ignored_on_host({"run": {**HOST["run"], "energyIdleSeconds": 30}}), True),
    ("entries-none", lambda _t: (list(effective_view.entries({})), effective_view.entry_count({})), ([], 0)),
    ("entries-nested", lambda _t: (list(effective_view.entries(NESTED)), effective_view.entry_count(NESTED)),
     ([("BC", "Cipher", "AES", {"keySizes": [128]}), ("BC", "Cipher", "AES@g", {}), ("BC", "Mac", "HmacSHA256", {})], 3)),
    *((f"default-{key}", lambda _t, key=key: defaults.at(key), value) for key, value in [
        ("run.metrics", ["TIME"]), ("run.launchRetries", 2), ("run.energyIdleSeconds", 120), ("run.orderSeed", None),
        ("run.thermalGate.discardLimit", 5), ("run.thermalGate.temperatureKeptCelsius", None)]),
    # the --energy-python scripts' copy of the rule cannot reach the library: its defaults are compared with the written ones
    ("energy-capture-defaults", lambda _t: {"capture": energy_capture.capture({}), "source": energy_capture.source(None)},
     {key: defaults.at("run.harness.energy")[key] for key in ("capture", "source")}),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in READS])
def test_effective_view_read(tmp_path, read, value):
    assert read(tmp_path) == value


# id, the read, the refusal's code, its words after the code (a missing field's are its path, then " in effective.yaml")
REFUSALS = [
    ("missing-processRepetitions", lambda: RunView({}).process_repetitions, "missing_field", "run.processRepetitions"),
    ("missing-resumeBlockRuns", lambda: RunView({"run": {}}).resume_block_runs, "missing_field", "run.resumeBlockRuns"),
    ("missing-caseCooldownSeconds", lambda: passes.pass_views(RunView({"run": {"metrics": ["TIME"]}}), {"none"}), "missing_field", "run.caseCooldownSeconds"),
    ("missing-energyIdleSeconds", lambda: RunView({"run": {}}).energy_idle_seconds, "missing_field", "run.energyIdleSeconds"),
    ("missing-warmup-iterations", warmup_without("iterations"), "missing_field", "run.warmup.iterations"),
    ("missing-warmup-jobs", warmup_without("jobs"), "missing_field", "run.warmup.jobs"),
    ("missing-warmup-cases", warmup_without("cases"), "missing_field", "run.warmup.cases"),
    ("missing-metrics-pass-views", lambda: passes.pass_views(RunView({"run": {}}), {"none"}), "missing_field", "run.metrics"),
    ("missing-metrics", lambda: RunView({"run": {}}).metrics, "missing_field", "run.metrics"),
    ("missing-orderSeed", lambda: RunView({"run": {}}).order_seed, "missing_field", "run.orderSeed"),
    *((f"resumeBlockRuns-{v!r}", lambda v=v: RunView({"run": {"resumeBlockRuns": v}}).resume_block_runs, "not_positive", f"run.resumeBlockRuns {v}")
      for v in (1.5, True)),
    ("energyIdleSeconds-1.5", lambda: RunView({"run": {"energyIdleSeconds": 1.5}}).energy_idle_seconds, "not_positive", "run.energyIdleSeconds 1.5"),
    *((f"orderSeed-{v!r}", lambda v=v: RunView({"run": {"orderSeed": v}}).order_seed, "invalid", f"run.orderSeed {v!r}, expected a whole number")
      for v in (1.5, "7", True)),
]


@pytest.mark.parametrize("read, code, names", [pytest.param(*row[1:], id=row[0]) for row in REFUSALS])
def test_run_view_refusal(capsys, read, code, names):
    with pytest.raises(CommandError) as refused:
        read()
    line = f"{code}: {names}" + (" in effective.yaml" if code == "missing_field" else "")
    assert (refused.value.code, str(refused.value)) == (code, line)
    exit_line(refused.value)
    assert capsys.readouterr().err == f"error: {line}\n"


def test_an_unknown_view_field_is_an_attribute_error():
    with pytest.raises(AttributeError):
        RunView({}).typo


def limit_cases():
    document = yaml.safe_load((paths.repo().contract_documents / "run-limits.yaml").read_text())
    return [pytest.param(case, id=case["id"]) for case in document["cases"]]


@pytest.mark.parametrize("case", limit_cases())
def test_a_run_limit_is_refused_as_run_settings_refuses_it(case):
    [(_view, _field, path, read, _host)] = [row for row in effective_view.KEYS if row[2] == f"run.{case['key']}"]
    document = {"run": {case["key"]: case["value"]}}
    if case["refused"] is None:
        assert read(document, path) == case["value"]
    else:
        with pytest.raises(CommandError, match=f"^{case['refused']}"):
            read(document, path)
