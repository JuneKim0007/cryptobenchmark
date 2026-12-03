import json
import time
from pathlib import Path

import pytest

from testkit.capture import log_records
from testkit.compare import Matches

from cryptobench.shared.paths import PIPELINE_LOGS
from perfrepair.config.load import load
from perfrepair.config.stops import install_stops
from cryptobench.shared.errors.halt import Halt
from perfrepair.data_handler.outbound import benchmark_runner
from cryptobench.shared.errors.failures import BenchmarkRunError
from perfrepair.data_handler.outbound import benchmark_root, run_pipeline


@pytest.mark.parametrize("stage,flag", [("configure", None), ("bench", "--bench"), ("device", "--device")])
def test_runner_passes_stage_and_returns_manifest(bench_root, tmp_path, stage, flag):
    config = tmp_path / "c.yaml"
    seen = []
    manifest = run_pipeline(config, tmp_path / "benchmark", stage, bench_root, echo=seen.append, device=tmp_path / "d")
    assert manifest == (tmp_path / "benchmark" / "fake-device" / "manifest.yaml").resolve()
    argv = json.loads((tmp_path / "benchmark" / "argv.json").read_text())["argv"]
    assert argv[argv.index("--config") + 1] == str(config.resolve())
    assert ("--bench" in argv, "--device" in argv) == (flag == "--bench", flag == "--device")
    logs = list((tmp_path / "d" / PIPELINE_LOGS).iterdir())
    assert seen[0] == "line 0" and len(logs) == 1 and logs[0].read_text().startswith(f"# {stage}\n$ ")
    assert not (tmp_path / "benchmark" / "pipeline.log").exists()


def test_a_run_keeps_every_pipeline_call_in_its_own_transcript(bench_root, tmp_path, monkeypatch):
    config = tmp_path / "c.yaml"
    monkeypatch.setattr(benchmark_runner, "run_id", lambda: "r1")
    run_pipeline(config, tmp_path / "benchmark", "configure", bench_root, echo=None, device=tmp_path / "d")
    first = (tmp_path / "d" / PIPELINE_LOGS / "r1.log").read_text().count("\n")
    monkeypatch.setenv("FAKE_EXIT", "3")
    with pytest.raises(Halt, match=rf"full log {tmp_path / 'd' / PIPELINE_LOGS / 'r1.log'}:{first + 1};"):
        run_pipeline(config, tmp_path / "benchmark", "bench", bench_root, echo=None, device=tmp_path / "d")
    assert (tmp_path / "d" / PIPELINE_LOGS / "r1.log").read_text().splitlines()[first] == "# bench"


def test_each_transcript_line_is_on_disk_when_the_child_prints_it(bench_root, tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark_runner, "run_id", lambda: "r1")
    log, on_disk = tmp_path / "d" / PIPELINE_LOGS / "r1.log", []
    run_pipeline(tmp_path / "c.yaml", tmp_path / "benchmark", "configure", bench_root, device=tmp_path / "d",
                 echo=lambda line: on_disk.append(line in log.read_text().splitlines()))
    assert on_disk and all(on_disk)


def tail_of_a_failure(bench_root, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_EXIT", "3")
    run_pipeline(tmp_path / "c.yaml", tmp_path / "out", benchmark=bench_root, echo=None, tail=5, device=tmp_path)


def no_manifest(bench_root, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_NO_MANIFEST", "1")
    run_pipeline(tmp_path / "c.yaml", tmp_path / "out", benchmark=bench_root, echo=None, device=tmp_path)


def no_identity(bench_root, tmp_path, monkeypatch):
    benchmark_runner.identify(tmp_path / "c.yaml", False, benchmark=bench_root)


def no_root(bench_root, tmp_path, monkeypatch):
    benchmark_root(tmp_path / "nowhere")


def unknown_stage(bench_root, tmp_path, monkeypatch):
    run_pipeline(tmp_path / "c.yaml", tmp_path / "out", "measure", bench_root, device=tmp_path)


# id, the call -> its refusal's type and line ({tmp} for the test's folder)
@pytest.mark.parametrize("call, refusal", [
    pytest.param(tail_of_a_failure, (Halt, Matches(r"pipeline_failed: pipeline exited 3 \(configure\); error: fake failure; full log \{tmp\}/log/pipeline/[0-9TZ]+-[0-9a-f]+\.log:1; last lines:\nline 56\nline 57\nline 58\nline 59\nerror: fake failure")), id="a-failure-carries-the-tail-not-the-head"),
    pytest.param(no_manifest, (BenchmarkRunError, Matches(r"pipeline_failed: pipeline exited 0 but wrote no manifest; full log \{tmp\}/log/pipeline/[0-9TZ]+-[0-9a-f]+\.log:1")), id="a-run-that-wrote-no-manifest"),
    pytest.param(no_identity, (BenchmarkRunError, Matches(r"identify_failed: pipeline --identify exited 2; last lines:\nusage: pipeline\.py .*\npipeline\.py: error: unrecognized arguments: --identify")), id="identify-without-an-identity-line"),
    pytest.param(no_root, (BenchmarkRunError, "invalid: no apps/benchmark-runner/pipeline.py under {tmp}/nowhere: pass the benchmark root or set CRYPTOBENCH_ROOT"), id="a-benchmark-root-that-is-not-one"),
    pytest.param(unknown_stage, (ValueError, "stage 'measure' is not one of ('configure', 'bench', 'device')"), id="an-unknown-stage"),
])
def test_refused(bench_root, tmp_path, monkeypatch, call, refusal):
    with pytest.raises(Exception) as e:
        call(bench_root, tmp_path, monkeypatch)
    assert (type(e.value), str(e.value).replace(str(tmp_path), "{tmp}")) == refusal


def test_benchmark_root_lookup(bench_root, fake_pipeline):
    fake_pipeline(root=bench_root)
    assert benchmark_root() == bench_root.resolve()


def test_without_cryptobench_root_the_checkout_holding_perf_repair_is_the_benchmark(monkeypatch):
    monkeypatch.delenv("CRYPTOBENCH_ROOT")
    assert benchmark_root() == Path(__file__).resolve().parents[3]


def test_the_child_never_sees_the_model_secrets(bench_root, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("KEEP_ME", "1")
    run_pipeline(tmp_path / "c.yaml", tmp_path / "out", benchmark=bench_root, echo=None, device=tmp_path)
    env = json.loads((tmp_path / "out" / "argv.json").read_text())["env"]
    assert "KEEP_ME" in env and "ANTHROPIC_API_KEY" not in env


def test_a_hung_pipeline_is_killed_with_its_children_as_one_coded_stop(bench_root, tmp_path, monkeypatch):
    (tmp_path / "perfrepair.yaml").write_text("timeouts: {pipeline: 1}\n")
    install_stops(load(tmp_path / "perfrepair.yaml", {}, {}))
    monkeypatch.setenv("FAKE_HANG", "1")
    started = time.monotonic()
    with log_records("events") as events, pytest.raises(Halt) as e:
        run_pipeline(tmp_path / "c.yaml", tmp_path / "out", "device", benchmark=bench_root, echo=None, device=tmp_path)
    assert time.monotonic() - started < 20 and e.value.code == "pipeline_timeout"
    [event] = [ev for ev in events if ev.data.get("code") == "pipeline_timeout"]
    assert event.item == "device" and event.data["seconds"] == 1 and "ran past 1s" in event.detail


def test_the_relayed_lines_take_the_tty_stream_and_threshold(bench_root, tmp_path, capsys):
    from cryptobench.shared.log.levels import CRYPTO_ERROR
    from cryptobench.shared.log.tty import TTY, set_tty_level
    TTY.info_stream = "stderr"
    run_pipeline(tmp_path / "c.yaml", tmp_path / "benchmark", "configure", bench_root, device=tmp_path / "d")
    out, err = capsys.readouterr()
    assert out == "" and "line 0" in err.splitlines()
    set_tty_level(CRYPTO_ERROR)
    run_pipeline(tmp_path / "c.yaml", tmp_path / "benchmark", "configure", bench_root, device=tmp_path / "d")
    assert capsys.readouterr() == ("", "")


def test_every_command_takes_the_log_flags():
    from cryptobench.shared.log.levels import CRYPTO_ERROR
    from cryptobench.shared.log.tty import TTY
    from perfrepair.log.__main__ import main as log_summary
    assert log_summary(["-q", "summary", "/no/such/device"]) == 66 and TTY.level == CRYPTO_ERROR
