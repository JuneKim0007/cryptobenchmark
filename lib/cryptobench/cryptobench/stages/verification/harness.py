"""A --harness run: perf-repair's scopes generated and interop-checked on the device, original against patched; nothing is timed."""
import pathlib, shutil, time

from cryptobench.pipeline.took import elapsed
from cryptobench.shared.log.attach import bind
from cryptobench.shared.log.crypto_log import INFO_LINE, process_log
from cryptobench.shared.log.stdout import WROTE, label, line
from cryptobench.shared import paths
from cryptobench.shared.device import instrumentation, reconnect
from cryptobench.shared.device.adb import ONE_PASSED
from cryptobench.shared.device.identity import capture_id
from cryptobench.shared.device.plan import push, warn_suppressed
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.results import layout as results_layout
from cryptobench.shared.results.manifest import manifest
from cryptobench.stages.verification.scope import generate as scope_generate
from cryptobench.stages.verification.scope import results as scope_results
from cryptobench.stages.verification.scope.harness import HarnessError


def generate_scopes(options, scoped):
    started = time.monotonic()
    plan, compiled = scope_generate.generate(options.harness, paths.repo().gradle_root, scoped)
    elapsed(f"generate and compile {len(compiled)} scopes", started)
    if not compiled:
        raise CommandError(f"nothing_to_check: no scope compiled, see {scoped.parent / paths.SCOPED_PLAN_FAILED}")
    process_log.data(WROTE, plan)
    return plan


def require_harness_device(harness, capture):
    """A harness belongs to one device's folder; another device's numbers there would read as that device's."""
    built_for = paths.RunTree(harness.parent.parent).manifest
    if built_for.is_file():
        wanted, attached = read_yaml(built_for).get("deviceId"), capture_id(capture)
        if wanted != attached:
            raise CommandError(f"harness_other_device: {harness} was built for {wanted}, the attached device is {attached}")


def scoped_interop(device, waits, into):
    """ScopedInterop in its own process: every scope's verdict."""
    interop = paths.Scoped(into).interop
    interop.unlink(missing_ok=True)
    into.mkdir(parents=True, exist_ok=True)
    result = f"{device.files}/{paths.SCOPED_INTEROP}"
    instrumentation.run(device, waits, instrumentation.Instrumented("ScopedInterop", cleared=(result,), cleared_dirs=(f"{device.files}/{paths.DeviceDirs.SCOPE_KEYS}",),
                                                                     passed=ONE_PASSED, pulled=((result, interop),)))
    return interop


def check_scopes(options, configuration, device, results, scoped, plan, shipped, discover):
    """The interop check in one process; the files for the manifest. discover is discovery written in place into results."""
    found = discover(options, configuration, device, results, shipped)
    effective, capture, trial, files = found.effective, found.capture, found.trial, found.files
    require_harness_device(pathlib.Path(options.harness).resolve(), capture)
    waits = reconnect.Reconnect.of(device, options)
    warn_suppressed(options)
    waits.retried(lambda: push(device, [effective, capture, trial]), "the plan push")
    started = time.monotonic()
    INFO_LINE(line(label("check"), "ScopedInterop on the device"))
    interop = scoped_interop(device, waits, scoped)
    record = scope_results.merge(plan, interop)
    files.update(scopedPlan=plan, scopedInterop=interop)
    for scope in record["scopes"]:
        INFO_LINE(line(label("scope"), f"{scope['id']} {scope['status']}" + (f": {scope['reason']}" if scope.get("reason") else "")
                       + (f" ({scope['interop'].get('reason')})" if scope.get("interop", {}).get("reason") else "")))
    elapsed("interop check", started)
    return files


def keep_failed_plan(scoped):
    """The rollback removes scoped/; the plan of the failed run is kept beside it."""
    plan, kept = paths.Scoped(scoped).plan, paths.RunTree(scoped.parent).scoped_plan_failed
    if plan.is_file():
        shutil.copyfile(plan, kept)
        INFO_LINE(line(label("kept"), kept))


def harness_run(options, configuration, device, results, shipped, discover, reported):
    """reported is the entry point's: a CommandError's error line comes before the kept plan's line."""
    paths.RunTree(results).scoped_plan_failed.unlink(missing_ok=True)
    try:
        with results_layout.kept_until_replaced(paths.RunTree(results).scoped.root) as scoped:
            try:
                with reported():
                    plan = generate_scopes(options, scoped)
                    bind(results)
                    files = check_scopes(options, configuration, device, results, scoped, plan, shipped, discover)
            except (HarnessError, scope_generate.GenerateError, scope_results.ScopeResultError) as error:
                keep_failed_plan(scoped)
                raise CommandError(str(error)) from None
            except BaseException:
                keep_failed_plan(scoped)
                raise
            manifest(results, "device", configuration, files)
    finally:
        scope_generate.clean(paths.repo().gradle_root)


def checked_folder(options):
    if options.results:
        raise CommandError("--results: a --harness run writes checked/ beside its harness.yaml")
    checked = pathlib.Path(options.harness).resolve().parent / paths.CHECKED
    results_layout.warn_if_temp(checked)
    return checked
