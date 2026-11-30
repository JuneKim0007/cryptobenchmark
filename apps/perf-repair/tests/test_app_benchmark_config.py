from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from perfrepair.device.measures import owned_config
from perfrepair.dto.perf_mode import GENERIC_MODE
from perfrepair.guide import app_steps as steps


def device_step(app_config):
    def read(_tmp_path, monkeypatch):
        seen = []
        monkeypatch.setattr(steps, "run_pipeline", lambda config, *a, **k: seen.append(config) or Path("m.yaml"))
        g = SimpleNamespace(config=Path("device.yaml"), app_config=app_config, echo=print, app_id="a", device=Path("no-such-device"),
                            paths=SimpleNamespace(root=Path("r"), harness=Path("h.yaml")), mode=SimpleNamespace(perf=GENERIC_MODE))
        steps.device(g)
        return seen[0]
    return read


def owned_on_device(tmp_path, _monkeypatch):
    base = tmp_path / "global.yaml"
    base.write_text("schemaVersion: 1\nselection: {testSet: x.yaml}\nrun: {inputSizes: [64]}\n")
    made = owned_config(base, tmp_path / "app", GENERIC_MODE, on_device=True)
    return made.relative_to(tmp_path).as_posix(), yaml.safe_load(made.read_text())["run"]


@pytest.mark.parametrize("read, value", [
    (device_step(Path("app.yaml")), Path("app.yaml")),
    (device_step(None), Path("device.yaml")),
    (owned_on_device, ("app/metrics-global.yaml", {"inputSizes": [64], "metrics": ["TIME", "ALLOCATION"]})),
], ids=["the-app-step-runs-on-the-harness-config", "unset-falls-back-to-the-device-config", "the-app-step-measures-what-its-perf-mode-needs"])
def test_config(tmp_path, monkeypatch, read, value):
    assert read(tmp_path, monkeypatch) == value
