"""The device stage on a fake pipeline: what reruns, what is reused, how many device runs, what a perf mode measures; no model, no device."""
from pathlib import Path

import pytest
import yaml

from cryptobench.shared.errors.halt import Halt
from cryptobench.shared.log.event import END
from cryptobench.shared.paths import PRIMITIVES, RunTree
from perfrepair import run_dir as rd
from perfrepair.catalog.screening import SCREENING
from perfrepair.check.run import validate_run
from perfrepair.config.load import load
from perfrepair.config.stops import install_stops
from perfrepair.data_handler.outbound.benchmark_runner import run_pipeline
from perfrepair.device import stage as device_stage, stage_run
from perfrepair.device.measures import switched_on
from perfrepair.device.stage_pass import DEVICE_PROBES
from perfrepair.dto.metrics import TIME
from perfrepair.dto.perf_mode import PerfMode
from perfrepair.screen.catalog import load_catalog, screening_catalog
from testkit.capture import log_records
from testkit.fakes.pipeline import ROOT as FAKE
from testkit.flows.perf_repair.stage import ALL_RAN, pipeline_runs as runs, stage
from testkit.flows.perf_repair.names import FOLDER
from testkit.flows.perf_repair.steps import Keep


PRIMITIVES_HEADER = ["type", "algorithm", "provider", "operation", "keySize", "phase", "variant", "status", "timeNs@1024", "allocationCount@1024",
                     "timeNs.n", "allocationCount.n", "timeNs.cv", "allocationCount.cv"]


class Stage:
    """A device-stage run of a flow: probe_device's keywords; its result is kept under name (the last one is "last")."""

    def __init__(self, name="last", perf=None, **kw):
        self.name, self.kw = name, {**kw, **({"perf": PerfMode.parse(perf)} if perf else {})}


def edit(name, old, new):
    """A file of the device folder (a RunTree attribute) with its first old replaced by new."""
    def change(root, config, patch):
        path = getattr(RunTree(root / FOLDER), name)
        path.write_text(path.read_text().replace(old, new, 1))
    return change


def drop_table_digests(root, config, patch):
    path = RunTree(root / FOLDER).device
    record = yaml.safe_load(path.read_text())
    del record["primitives"]
    path.write_text(yaml.safe_dump(record))


def add_bundled(root, config, patch):
    config.write_text(config.read_text().replace("bundled: []", "bundled: [{artifact: 'g:a:1', create: X}]"))


def edited_catalog(tmp):
    edited = tmp / "screening.yaml"
    if not edited.exists():
        edited.write_text(Path(SCREENING).read_text() + "\n# edited\n")
    return load_catalog(edited)


def probe_only(mode, *extra):
    return lambda root, config, patch: run_pipeline(config, root, mode, benchmark=FAKE, echo=None, extra=("--probe", *extra), device=root)


def interrupt(on):
    return lambda root, config, patch: patch.setenv("FAKE_INTERRUPT", "1") if on else patch.delenv("FAKE_INTERRUPT")


def record_of(folder):
    record, problem = rd.load_device_record(folder)
    return problem, record


def fresh(root, done):
    problem, record = record_of(done["last"].folder)
    return (done["last"].ran, len(runs(root)), problem, record.deviceId, done["last"].folder.name, sorted(record.inputs), record.runtime,
            RunTree(done["last"].folder).primitives.read_text().splitlines()[:2], sorted(record.primitives), all(record.primitives.values()))


# id, the steps (a Stage, a change given root, config and monkeypatch, or a Keep given root), the read of (root, the stages kept), its value
RERUNS = [
    ("a-fresh-root-runs-every-stage-once-and-records-it-with-the-table-s-digests", [Stage()], fresh,
     (ALL_RAN, 1, None, FOLDER, FOLDER, ["bundled", "code", "config", "names", "screening"], {"model": "test"}, ["#schemaVersion\t3", "\t".join(PRIMITIVES_HEADER)],
      ["measurements", "rows", "screen"], True)),
    ("nothing-changed-reuses-everything-with-no-device-run",
     [Stage(), Keep("items", lambda root: (root / FOLDER / "grouping/items.json").stat().st_mtime_ns), Stage()],
     lambda root, done: (done["last"].ran, len(runs(root)), (root / FOLDER / "grouping/items.json").stat().st_mtime_ns - done["items"]), ([], 1, 0)),
    ("a-hand-edited-measurements-json-rebuilds-only-the-table",
     [Stage(), edit("measurements", '"comparability": [', '"comparability": ["edited", '), Stage()],
     lambda root, done: done["last"].ran, ["primitives"]),
    ("refresh-rebuilds-only-the-table", [Stage(), Stage(refresh=True)], lambda root, done: (done["last"].ran, len(runs(root))), (["primitives"], 1)),
    ("a-record-without-the-table-s-digests-rebuilds-only-the-table", [Stage(), drop_table_digests, Stage()], lambda root, done: done["last"].ran,
     ["primitives"]),
    ("a-table-in-an-older-schema-is-rebuilt-alone", [Stage(), edit("primitives", "#schemaVersion\t3", "#schemaVersion\t2"), Stage()],
     lambda root, done: done["last"].ran, ["primitives"]),
    ("a-provider-added-to-bundled-reruns-the-device-stage-under-the-same-id", [Stage("first"), add_bundled, Stage()],
     lambda root, done: (done["first"].folder.name, done["last"].folder.name, done["last"].ran, len(runs(root))), (FOLDER, FOLDER, ALL_RAN, 2)),
    ("an-edited-global-yaml-reruns-from-the-probe", [Stage(), lambda root, config, patch: config.write_text(config.read_text() + "run: {seed: 7}\n"),
                                                     Stage()], lambda root, done: done["last"].ran, ALL_RAN),
    ("an-edited-screening-catalog-rescreens-only", [Stage(), Stage(catalog=edited_catalog)],
     lambda root, done: (done["last"].ran, len(runs(root)), yaml.safe_load((done["last"].folder / "device.yaml").read_text())["inputs"]["screening"]),
     lambda tmp: (["screen", "primitives"], 1, edited_catalog(tmp).sha256)),
    ("measurements-of-an-older-schema-rerun-inbound-without-a-device-run", [Stage(), edit("measurements", '"schemaVersion": 4', '"schemaVersion": 3'), Stage()],
     lambda root, done: (done["last"].ran, len(runs(root))), (["inbound", "primitives"], 1)),
    ("a-probe-only-run-is-kept-and-the-benchmark-reuses-its-capture", [probe_only("configure"), Stage()],
     lambda root, done: (done["last"].ran[0], runs(root)[-1].split(" --results ")[-1].split(" ", 1)[-1]), ("benchmark", "--bench --discovery reuse")),
    ("on-a-device-the-benchmark-run-probes-again-and-says-so", [probe_only("device"), Stage(on_device=True)],
     lambda root, done: (done["last"].ran, runs(root)[-1].split(" --results ")[-1].split(" ", 1)[-1]), (ALL_RAN, "--device")),
    ("an-interrupted-benchmark-leaves-no-record-and-the-next-call-runs-it-all",
     [Stage("first"), add_bundled, interrupt(True), Stage("interrupted", raises=(Halt, "^pipeline_failed: ")),
      Keep("left", lambda root: (RunTree(root / FOLDER).device.exists(), RunTree(root / FOLDER).manifest.exists())), interrupt(False), Stage()],
     lambda root, done: (done["left"], done["last"].ran), ((False, False), ALL_RAN)),
    ("an-interrupted-grouping-build-leaves-no-record-claiming-it",
     [Stage(), add_bundled, lambda root, config, patch: patch.setattr(stage_run, "build_stage", interrupted),
      Stage("interrupted", raises=(KeyboardInterrupt, None)), Keep("left", lambda root: RunTree(root / FOLDER).device.exists()),
      lambda root, config, patch: patch.setattr(stage_run, "build_stage", BUILD), Stage()],
     lambda root, done: (done["left"], done["last"].ran), (False, ["inbound", "screen", "primitives"])),
    ("a-generated-config-is-the-base-of-the-next-run-so-nothing-reruns", [Stage(perf="generic", on_device=True), Stage(perf="generic", on_device=True)],
     lambda root, done: done["last"].ran, []),
    ("a-perf-mode-that-changes-what-is-measured-reruns-the-benchmark", [Stage(perf=["latency"], on_device=True), Stage(perf="generic", on_device=True)],
     lambda root, done: done["last"].ran, ALL_RAN),
]
BUILD = stage_run.build_stage


def interrupted(*_, **__):
    raise KeyboardInterrupt


def walk(root, config, patch, tmp, steps):
    done = {}
    for step in steps:
        if isinstance(step, Keep):
            done[step.name] = step.read(root)
        elif isinstance(step, Stage):
            # a keyword given as a function is made in the test's folder
            kw = {k: v(tmp) if callable(v) else v for k, v in step.kw.items()}
            raises = kw.pop("raises", None)
            if raises:
                with pytest.raises(raises[0], match=raises[1]):
                    stage(root, config, **kw)
            else:
                done[step.name] = done["last"] = stage(root, config, **kw)
        else:
            step(root, config, patch)
    return done


@pytest.mark.parametrize("steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in RERUNS])
def test_reruns(setup, tmp_path, monkeypatch, steps, read, value):
    root, config = setup
    done = walk(root, config, monkeypatch, tmp_path, steps)
    assert read(root, done) == (value(tmp_path) if callable(value) else value)


def measured(made):
    generated = RunTree(made.folder).metrics_config
    return yaml.safe_load(generated.read_text())["run"]["metrics"] if generated.is_file() else None


def stops(text):
    def install(tmp_path):
        (tmp_path / "perfrepair.yaml").write_text(text)
        install_stops(load(tmp_path / "perfrepair.yaml", {}, {}))
    return install


def coded(events, prefix):
    return [(e.data["code"], e.outcome) for e in events if str(e.data.get("code")).startswith(prefix)]


# id, global.yaml's run block, stops, the perf mode, on a device, the read of (made, events, config, root), its value (a callable takes config)
METRICS = [
    ("generic-on-a-host-measures-time-and-the-config-keeps-its-digest", "", None, "generic", False,
     lambda m, ev, c, r: (measured(m), m.config), lambda c: (None, c.resolve())),
    ("generic-on-a-device-measures-time-and-allocation-through-a-generated-config", "", None, "generic", True, lambda m, ev, c, r: measured(m),
     ["TIME", "ALLOCATION"]),
    ("generic-with-no-energy-capture-fires-no-code-whatever-stops-says", "",
     stops("stops: {perf_mode_maybe_unmeasured: stop, perf_mode_unmeasured: stop}\n"), "generic", True, lambda m, ev, c, r: coded(ev, "perf_mode"), []),
    ("a-strict-allocation-on-a-device-is-measured-not-stopped", "", None, ["memAlloc"], True, lambda m, ev, c, r: measured(m), ["TIME", "ALLOCATION"]),
    ("stops-warn-turns-perf-mode-unmeasured-into-a-warning-and-the-device-stage-runs", "", stops("stops: {perf_mode_unmeasured: warn}\n"),
     ["latency", "memAlloc"], False, lambda m, ev, c, r: (coded(ev, "perf_mode_unmeasured"), len(runs(r))), ([("perf_mode_unmeasured", "warn")], 1)),
    ("a-differing-user-run-metrics-warns-once-and-perf-mode-wins", "run: {metrics: [TIME, ALLOCATION]}\n", None, "generic", False,
     lambda m, ev, c, r: ([(e.outcome, e.detail) for e in ev if e.data.get("code") == "run_metrics_overridden"], measured(m)),
     lambda c: ([("warn", f"{c} sets run.metrics ['TIME', 'ALLOCATION']; perfMode generic measures ['TIME'] on the host JVM harness (--bench)")],
                ["TIME"])),
    ("a-user-run-metrics-that-matches-is-silent-and-rewrites-nothing", "run: {metrics: [ALLOCATION, TIME]}\n", None, "generic", True,
     lambda m, ev, c, r: (coded(ev, "run_metrics_overridden"), measured(m)), ([], None)),
    ("what-the-config-would-refuse-beside-the-metrics-goes-too", "run: {metrics: [TIME, ALLOCATION], passes: {timing: {samples: 3}, allocation: "
     "{samples: 2}}, harness: {energy: {capture: measured}}}\n", None, "generic", False,
     lambda m, ev, c, r: (lambda run: (run["metrics"], list(run["passes"]), run["harness"]["energy"]["capture"]))(
         yaml.safe_load(RunTree(m.folder).metrics_config.read_text())["run"]), (["TIME"], ["timing"], "none")),
    ("unselected-energy-on-a-device-is-logged-not-refused", "", None, ["energy", "latency"], True,
     lambda m, ev, c, r: [e.detail for e in ev if "energyJ is selected but" in (e.detail or "")],
     lambda c: [f"energyJ is selected but {c} does not set run.harness.energy.capture: measured; only cases a test set turns it on for get it, "
                "the rest are no_evidence"]),
    ("run-level-energy-unselected-is-logged-not-refused", "run: {harness: {energy: {capture: measured}}}\n", None, ["latency"], True,
     lambda m, ev, c, r: [e.detail for e in ev if e.data.get("code") == "perf_mode_extra"],
     lambda c: [f"{c} measures energyJ, which perfMode latency does not select; device time no decision reads"]),
]


@pytest.mark.parametrize("run, installed, perf, on_device, read, value", [pytest.param(*row[1:], id=row[0]) for row in METRICS])
def test_metrics(setup, tmp_path, run, installed, perf, on_device, read, value):
    root, config = setup
    config.write_text(config.read_text() + run)
    if installed:
        installed(tmp_path)
    with log_records("events") as events:
        made = stage(root, config, on_device=on_device, perf=PerfMode.parse(perf))
    assert read(made, events, config, root) == (value(config) if callable(value) else value)


@pytest.mark.parametrize("perf, metric", [(["energy"], "energyJ"), (["latency", "memAlloc"], "allocationCount")], ids=["energy", "allocation"])
def test_a_strict_metric_the_host_cannot_measure_stops_and_names_the_harness(setup, perf, metric):
    root, config = setup
    with pytest.raises(Halt) as stopped:
        stage(root, config, perf=PerfMode.parse(perf))
    assert (stopped.value.code, metric in stopped.value.detail, "host JVM harness" in stopped.value.detail) == ("perf_mode_unmeasured", True, True)
    assert "run.metrics" not in stopped.value.detail and "run.metrics" not in stopped.value.next_step and runs(root) == []


def test_a_missing_module_stops_before_any_pipeline_run(setup, fake_pipeline):
    root, config = setup
    fake_pipeline(missing_dependency="matplotlib")
    with pytest.raises(Halt) as stopped:
        stage(root, config, perf=PerfMode.parse("generic"))
    assert (stopped.value.code, stopped.value.detail, runs(root)) == ("missing_dependency", "matplotlib; pip install -r requirements.txt", [])


def test_a_probe_that_names_another_device_stops(setup, monkeypatch):
    root, config = setup
    real = device_stage.identify
    monkeypatch.setattr(device_stage, "identify", lambda *a: {**real(*a), "deviceId": "other-api36-00000000"})
    with pytest.raises(ValueError, match=r"^device_id_changed: --identify named other-api36-00000000, the probe wrote fake-api36-00000000$"):
        stage(root, config)


def test_the_folder_validator_checks_the_table_against_its_inputs(setup):
    root, config = setup
    first = stage(root, config)
    assert validate_run(first.folder, screening_catalog(None))[PRIMITIVES] == []
    path = RunTree(first.folder).primitives
    path.write_text("\n".join(path.read_text().splitlines()[:-1]) + "\n")
    assert validate_run(first.folder, screening_catalog(None))[PRIMITIVES][0].endswith(": missing")


@pytest.mark.parametrize("detect, ran_with", [(None, [("ran", DEVICE_PROBES)]), (lambda _: [], [])], ids=["whole", "scoped"])
def test_on_a_device_only_a_whole_run_reports_the_probe_as_ran_with_the_benchmark(setup, detect, ran_with):
    root, config = setup
    probe_only("device")(root, config, None)
    with log_records("events") as events:
        stage(root, config, on_device=True, detect=detect)
    assert [(e.outcome, e.detail) for e in events if (e.step, e.event, e.data.get("ranWith")) == ("probe", END, "benchmark")] == ran_with


def test_several_apps_only_a_strict_one_makes_a_metric_required(setup):
    root, config = setup
    made = stage(root, config, on_device=False, perf=PerfMode.union([PerfMode.parse("generic"), PerfMode.parse(["latency"])]), required=(TIME,))
    assert measured(made) is None


def test_switched_on_reads_the_metrics_and_the_energy_capture():
    assert switched_on({"run": {"metrics": ["TIME"], "harness": {"energy": {"capture": "measured"}}}}) == {"TIME", "energy"}
