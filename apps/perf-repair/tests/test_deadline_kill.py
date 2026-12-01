"""A pipeline past its timeout gets SIGTERM with its group and writes its partial manifest; one deaf to it is
SIGKILLed once the grace has passed."""
import time

import pytest

from cryptobench.shared.errors.halt import Halt
from perfrepair.config.load import load
from perfrepair.config.stops import install_stops
from perfrepair.data_handler.outbound import benchmark_runner, run_pipeline
from testkit.compare import Band

TRAPS_TERM = """import os, pathlib, signal, sys, time
results = pathlib.Path(sys.argv[sys.argv.index("--results") + 1])
results.mkdir(parents=True, exist_ok=True)
def stopped(*_):
    (results / "partial.yaml").write_text("partial: {reason: interrupted}\\n")
    sys.exit(130)
signal.signal(signal.SIGTERM, %s)
(results / "pid").write_text(str(os.getpid()))
print("measuring", flush=True)
time.sleep(60)
"""


# id, the child's SIGTERM handler, the grace before SIGKILL -> the stop's code, its pid file and partial manifest, the seconds it took
@pytest.mark.parametrize("handler, grace, stopped", [
    pytest.param("stopped", None, ("pipeline_timeout", True, True, Band(0, 20)), id="sigterm-stops-it-and-its-partial-manifest-is-written"),
    pytest.param("signal.SIG_IGN", 1, ("pipeline_timeout", True, False, Band(2, 20)), id="one-deaf-to-sigterm-is-killed-once-the-grace-has-passed"),
])
def test_timeout(bench_root, tmp_path, monkeypatch, handler, grace, stopped):
    if grace:
        monkeypatch.setattr(benchmark_runner, "PIPELINE_GRACE_SECONDS", grace)
    (bench_root / "apps/benchmark-runner/pipeline.py").write_text(TRAPS_TERM % handler)
    (tmp_path / "perfrepair.yaml").write_text("timeouts: {pipeline: 1}\n")
    install_stops(load(tmp_path / "perfrepair.yaml", {}, {}))
    started = time.monotonic()
    with pytest.raises(Halt) as stop:
        run_pipeline(tmp_path / "c.yaml", tmp_path / "out", "device", benchmark=bench_root, echo=None, device=tmp_path)
    assert (stop.value.code, (tmp_path / "out/pid").is_file(), (tmp_path / "out/partial.yaml").is_file(), time.monotonic() - started) == stopped
    assert "stopped with its children" in str(stop.value)
