"""A configure that fails once the probe wrote its capture keeps the stage under <unit>/failed/<stamp>/ with its log; the earlier unit is untouched."""
import pathlib, types

import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.device.identity import device_id
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.stages.discovery import discover
from testkit.fakes.device import RUNTIME

STAMP = "20260101T000000Z"
OPTIONS = types.SimpleNamespace(discovery="overwrite", stacktrace=False, stream=False)


def refusing_probe(monkeypatch, capture=True):
    """ProbeKt writes its capture and trial (or fails before them); ConfigureKt writes report.yaml, then refuses the selection."""
    def run(arguments, _stacktrace, _stream=False, *, main_class, **_options):
        if main_class == "ProbeKt":
            discovery = pathlib.Path(arguments.split()[0])
            if not capture:
                raise CommandError("probe_failed: the host JVM stopped")
            (discovery / f"probe_{STAMP}.yaml").write_text(yaml.safe_dump({"schemaVersion": 1, "runtime": RUNTIME, "providers": []}))
            (discovery / f"trial_{STAMP}.yaml").write_text("schemaVersion: 1\n")
            return [str(discovery / f"probe_{STAMP}.yaml"), str(discovery / f"trial_{STAMP}.yaml")]
        configured = pathlib.Path(arguments.split()[2])
        (configured / "report.yaml").write_text("schemaVersion: 1\nskipped: []\n")
        raise CommandError("nothing_selected: 0 includes, 0 skips; see report.yaml")
    monkeypatch.setattr(discover.gradle_runner, "run", run)


def test_a_refused_configure_keeps_its_stage_and_log_under_failed(tmp_path, monkeypatch):
    refusing_probe(monkeypatch)
    root = tmp_path / "results"
    earlier = root / device_id(RUNTIME)
    (earlier / "configuration").mkdir(parents=True)
    (earlier / "manifest.yaml").write_text("earlier\n")
    log_attach.attach("cryptobench", ())
    with log_attach.command_run():
        process_log.coded("results_in_temp: before the folder is known")
        with pytest.raises(CommandError, match="^nothing_selected"):
            discover.discover_published(OPTIONS, tmp_path / "global.yaml", None, root, [])
        [kept] = (earlier / paths.FAILED).iterdir()
        assert (kept / f"discovery/probe_{STAMP}.yaml").is_file() and (kept / "configuration/report.yaml").is_file()
        assert "results_in_temp" in (kept / paths.UNIT_CRYPTO_LOG).read_text()
    assert (earlier / "manifest.yaml").read_text() == "earlier\n" and sorted(p.name for p in earlier.iterdir()) == ["configuration", paths.FAILED, "manifest.yaml"]
    assert [p.name for p in root.iterdir()] == [device_id(RUNTIME)]


def test_a_failure_before_any_capture_keeps_nothing(tmp_path, monkeypatch):
    refusing_probe(monkeypatch, capture=False)
    root = tmp_path / "results"
    with pytest.raises(CommandError):
        discover.discover_published(OPTIONS, tmp_path / "global.yaml", None, root, [])
    assert list(root.iterdir()) == []


def test_a_probe_that_pulled_a_capture_keeps_its_stage_when_its_trial_is_missing(tmp_path, monkeypatch):
    def run(arguments, _stacktrace, _stream=False, *, main_class, **_options):
        discovery = pathlib.Path(arguments.split()[0])
        capture = discovery / f"probe_{STAMP}.yaml"
        capture.write_text(yaml.safe_dump({"schemaVersion": 1, "runtime": RUNTIME, "providers": []}))
        return [str(capture)]
    monkeypatch.setattr(discover.gradle_runner, "run", run)
    root = tmp_path / "results"
    with pytest.raises(CommandError, match=r"^missing_file: .*trial_"):
        discover.discover_published(OPTIONS, tmp_path / "global.yaml", None, root, [])
    [kept] = (root / device_id(RUNTIME) / paths.FAILED).iterdir()
    assert (kept / f"discovery/probe_{STAMP}.yaml").is_file()
