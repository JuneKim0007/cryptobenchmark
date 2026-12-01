"""The device stage on the fake pipeline: a results root, its config, and probe_device's runs."""
from perfrepair.device.stage import probe_device
from perfrepair.screen.catalog import screening_catalog
from testkit.fakes.pipeline import ROOT as FAKE_ROOT
from testkit.flows.perf_repair.names import TIMING

ALL_RAN = ["probe", "benchmark", "inbound", "screen", "primitives"]


def stage_setup(tmp_path):
    """A results root and the global.yaml the device stage runs with."""
    config = tmp_path / "global.yaml"
    config.write_text("schemaVersion: 1\nselection: {testSet: x.yaml}\nproviders: {bundled: []}\n")
    return tmp_path / "results", config


def stage(root, config, catalog=None, on_device=False, refresh=False, perf=TIMING, **kw):
    """probe_device on the fake pipeline: the folder made and the steps it ran."""
    return probe_device(root, catalog or screening_catalog(None), config, on_device, echo=lambda _: None, benchmark=FAKE_ROOT, perf=perf,
                        refresh=refresh, **kw)


def pipeline_runs(root):
    log = root / "runs.log"
    return log.read_text().splitlines() if log.is_file() else []
