from __future__ import annotations

import json
import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import Callable

from cryptobench.shared.paths import RunTree
from ...child.deadline import Deadline
from ...child.env import child_env
from ...config.timeouts import pipeline_seconds
from cryptobench.shared import paths
from cryptobench.shared.errors.failures import BenchmarkRunError
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log.attach import RUN_ENV, run_id
from cryptobench.shared.log.flags import captured
from cryptobench.shared.log.tty import relay
from cryptobench.shared.log import stdout
from cryptobench.shared.stop.child import PIPELINE_GRACE_SECONDS
from cryptobench.shared.stop.terminate import terminate

MISSING_DEPENDENCY = "missing_dependency: "
STAGES = {"configure": [], "bench": ["--bench"], "device": ["--device"]}


def benchmark_root(explicit: Path | str | None = None) -> Path:
    return paths.benchmark_root(explicit, error=BenchmarkRunError)


def _chosen(config: Path | None) -> list[str]:
    # None: pipeline.py resolves global.yaml itself (--config, CRYPTOBENCH_CONFIG, then its defaults)
    return ["--config", str(Path(config).resolve())] if config is not None else []


def check_dependencies(config: Path | None, on_device: bool, benchmark: Path | str | None = None) -> None:
    """apps/benchmark-runner/dependencies.py: the modules this device stage's pipeline would need, before anything spawns it."""
    root = benchmark_root(benchmark)
    command = [sys.executable, str(paths.repo(root).dependencies), *_chosen(config), "--device" if on_device else "--bench"]
    done = subprocess.run(command, cwd=root, capture_output=True, text=True, env=child_env(), check=False)
    if done.returncode == 0:
        return
    last = (done.stderr or done.stdout).strip().splitlines()[-1:] or [f"dependencies.py exited {done.returncode}"]
    line = last[0].removeprefix(stdout.ERROR)
    if line.startswith(MISSING_DEPENDENCY):
        terminate("missing_dependency", line.removeprefix(MISSING_DEPENDENCY), stage="device", step="preflight")
    raise BenchmarkRunError(line)


def identify(config: Path | None, on_device: bool, benchmark: Path | str | None = None) -> dict:
    """pipeline.py --identify: deviceId, mode, config and input digests, before any probe; nothing is written."""
    root = benchmark_root(benchmark)
    command = [sys.executable, str(paths.repo(root).pipeline), *_chosen(config), "--identify", *(["--device"] if on_device else [])]
    seconds = pipeline_seconds()
    with subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          env=child_env(), start_new_session=True) as process, Deadline(process, seconds, PIPELINE_GRACE_SECONDS) as deadline:
        lines = process.communicate()[0].splitlines()
    if deadline.expired:
        _timed_out("identify", seconds, None, None)
    found = stdout.last(stdout.IDENTITY, lines)
    if process.returncode != 0 or not found:
        raise BenchmarkRunError(f"identify_failed: pipeline --identify exited {process.returncode}; last lines:\n"
                                + "\n".join(lines[-10:]))
    return json.loads(found)


def require_connected(folder: Path, config: Path | None, on_device: bool, doing: str, benchmark: Path | str | None = None) -> None:
    """The attached device is the one the folder holds; `doing` says what must run on it."""
    connected = identify(config, on_device, benchmark)["deviceId"]
    if connected != folder.name:
        raise InputError(f"device_id_changed: the connected device is {connected}, the folder is {folder.name}; {doing}")


def transcript(device: Path) -> Path:
    """<device>/log/pipeline/<run id>.log: every pipeline call of one run appends to it."""
    path = RunTree(Path(device).resolve()).log.pipeline_run(run_id())
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _lines(path: Path) -> int:
    if not path.is_file():
        return 0
    with open(path) as f:
        return sum(1 for _ in f)


def _failed(stage: str, code: int, last: list[str], ref: str, app: str | None) -> None:
    """The one line of a failed call: its exit and last error line here, its tail only in the Halt's message."""
    errors = [line for line in last if line.lstrip().startswith(stdout.ERROR)] or [line for line in last if line.strip()]
    terminate("pipeline_failed", f"pipeline exited {code} ({stage})" + (f"; {errors[-1].strip()}" if errors else ""),
              stage="device", step="pipeline", item=stage, app=app, ref=ref, data={"exit": code, "stage": stage},
              trace=f"; full log {ref}; last lines:\n" + "\n".join(last))


def _timed_out(stage: str, seconds: int, ref: str | None, app: str | None) -> None:
    terminate("pipeline_timeout", f"pipeline ran past {seconds}s ({stage}); stopped with its children",
              stage="device", step="pipeline", item=stage, app=app, ref=ref, data={"seconds": seconds, "stage": stage})


def _stream(process: subprocess.Popen, log, tail: deque[str], echo: Callable[[str], None] | None) -> Path | None:
    """Every line into the transcript and the tail; the manifest the run says it wrote, its id known only to the run."""
    manifest = None
    for line in process.stdout:
        log.write(line)
        tail.append(line.rstrip("\n"))
        wrote = stdout.last(stdout.WROTE, (tail[-1],))
        manifest = Path(wrote) if wrote and wrote.endswith(f"/{paths.MANIFEST}") else manifest
        if echo:
            echo(tail[-1])
    return manifest


def run_pipeline(config: Path | None, results: Path | None, stage: str = "configure",
                 benchmark: Path | str | None = None, harness: Path | None = None,
                 echo: Callable[[str], None] | None = relay, tail: int = 40, extra: tuple[str, ...] = (),
                 app: str | None = None, *, device: Path) -> Path:
    """results: the root, unused with harness, where pipeline.py picks checked/ itself; device: the folder whose log/
    keeps the transcript."""
    if stage not in STAGES:
        raise ValueError(f"stage {stage!r} is not one of {tuple(STAGES)}")
    root = benchmark_root(benchmark)
    target = ["--harness", str(harness)] if harness else ["--results", str(Path(results).resolve())]
    command = [sys.executable, str(paths.repo(root).pipeline), *_chosen(config), *target, *STAGES[stage], *extra]
    log_path = transcript(device)
    # the call's first line, so a reference lands on this call among the run's others
    ref = f"{log_path}:{_lines(log_path) + 1}"
    last: deque[str] = deque(maxlen=tail)
    seconds = pipeline_seconds()
    # line-buffered: each line is on disk as the child prints it, so a killed run keeps its transcript
    with open(log_path, "a", buffering=1) as log, subprocess.Popen(
            command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
            env=captured(child_env(PYTHONUNBUFFERED="1", **{RUN_ENV: run_id()})), start_new_session=True) as process, \
            Deadline(process, seconds, PIPELINE_GRACE_SECONDS) as deadline:
        log.write(f"# {stage}" + (f" app {app}" if app else "") + "\n$ " + " ".join(command) + "\n")
        manifest = _stream(process, log, last, echo)
        code = process.wait()
    if deadline.expired:
        _timed_out(stage, seconds, ref, app)
    if code != 0:
        _failed(stage, code, list(last), ref, app)
    if manifest is None or not manifest.is_file():
        raise BenchmarkRunError(f"pipeline exited 0 but wrote no manifest; full log {ref}")
    return manifest
