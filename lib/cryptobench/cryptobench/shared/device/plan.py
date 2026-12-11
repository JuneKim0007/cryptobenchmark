"""The device plan: pushed and AOT-compiled with the run's stale captures and leftovers cleared, prepared and skipped pulled back or a kept
run's pushed again, read without keeping it, the per-run outputs cleared; a run's push with the energy settle's files; the androidx
suppressErrors arguments and their warning."""
import pathlib, tempfile

from cryptobench.shared import paths
from cryptobench.shared.device import captures
from cryptobench.shared.device.adb import PACKAGE, DeviceError
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.log.crypto_log import process_log

# the device's plan files: a launch without named cases lists afresh only where the host removed them
PLAN = (paths.PREPARED, paths.SKIPPED)


def plan_remotes(device):
    return tuple(f"{device.files}/{name}" for name in PLAN)


def pull_plan(device, preparation, partial=False):
    """The one device-side writer of a run's preparation/ (a host run's is written by ListCasesKt and BenchKt): the device's prepared.yaml
    and skipped.yaml. partial (a stopped process's plan) never replaces a plan preparation/ already holds, a kept run's or an earlier process's."""
    if partial and paths.Preparation(preparation).prepared.is_file():
        return
    preparation.mkdir(parents=True, exist_ok=True)
    for remote, name in zip(plan_remotes(device), PLAN):
        device.pull(remote, preparation / name)


def push_plan(device, preparation):
    """A kept run's prepared.yaml and skipped.yaml back on the device, in place of a listing's: a case launch edits only its own entry."""
    device.push_files(*(preparation / name for name in PLAN))


def device_plan(device):
    """The device's prepared.yaml as its document, read without touching preparation/ (the warm-up's listing)."""
    return read(device, paths.PREPARED, device.pull)


def recorded_skips(device):
    """The device's skipped.yaml as its document, read without touching preparation/; empty when it cannot be pulled."""
    return read(device, paths.SKIPPED, device.pull_optional)


def read(device, name, pull):
    with tempfile.TemporaryDirectory() as scratch:
        local = pathlib.Path(scratch) / name
        pull(f"{device.files}/{name}", local)
        return read_yaml(local, missing={})


def outputs(device, plan_files=()):
    """androidx's outputs, Jetpack's capture and scripts by exact path (the rails trace is written beside the capture), the plan's per-run files."""
    scripts = paths.DeviceDirs.JETPACK_SCRIPTS
    return (f"{device.media}/*-benchmarkData.json", f"{device.media}/*.perfetto-trace", f"{device.media}/*.trace", device.jetpack_trace,
            f"{paths.DeviceDirs.SCRATCH}/{scripts}", f"{device.media}/{scripts}", *(f"{device.files}/{name}" for name in (*plan_files, paths.CPU_PINS)))


def clear_outputs(device, plan_files=(), problems=None):
    """Only while no session or case of this run runs: stale captures stop before their files go; one the shell cannot remove is a warning."""
    captures.stale_stopped(device)
    for kept in device.shell(f"rm -f {' '.join(outputs(device, plan_files))} 2>&1; true").splitlines():
        # once per file per run: the run's problems already hold one a retry or an earlier process reported
        if kept.strip() and f"output_kept: {kept.strip()}" not in (problems or ()):
            process_log.coded(f"output_kept: {kept.strip()}")


def suppress_arguments(suppress):
    return ["-e", "androidx.benchmark.suppressErrors", suppress] if suppress else []


def warn_suppressed(options):
    """Once per run, before its push and the push's retries."""
    if options.suppress_errors:
        process_log.crypto_log(None, "errors_suppressed", f"suppressErrors {options.suppress_errors}: these numbers are not comparable to an unsuppressed run")


def push(device, plan, energy=None, problems=None, cleared=None):
    """dex2oat runs in the AOT compile, so the idle reading comes after it, never before; energy.yaml follows the reading; cleared: what
    runs once the stale captures are stopped (the before-run device state read)."""
    device.push_files(*plan)
    # Without androidx.benchmark's gradle plugin nothing AOT-compiles the APKs, and Jetpack fails
    # every case with NOT-AOT-COMPILED.
    for package in (PACKAGE, f"{PACKAGE}.test"):
        compiled = device.shell(f"cmd package compile -f -m speed {package}")
        if "Success" not in compiled:
            raise DeviceError(f"AOT compile {package}: {compiled.strip()}")
    # a skipped.yaml an earlier run left must not answer this run's first listing
    clear_outputs(device, PLAN, problems)
    if cleared:
        cleared()
    if energy:
        device.push_files(energy())
