"""Discover and configure: the probe, ConfigureKt or ProbeKt, effective.yaml, and the device folder the capture names."""
import pathlib, shutil, time
from cryptobench.shared.results import skipped
from dataclasses import dataclass

from cryptobench.shared.settings import effective_view
from cryptobench.shared.device import gradle_runner, reconnect
from cryptobench.shared.device.identity import capture_id, device_id
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared import paths
from cryptobench.shared.results import layout as results_layout
from cryptobench.shared.settings import bundled
from cryptobench.stages.discovery import build_versions, capture_files, facts, probe_store
from cryptobench.stages.discovery.probe import probe
from cryptobench.pipeline.took import elapsed
from cryptobench.shared.log.stdout import WROTE, label, line
from cryptobench.shared.document.document import parse_yaml
from cryptobench.shared.log.crypto_log import INFO_LINE, process_log


def summary(effective):
    view = effective_view.read(effective)
    for warning in view["warnings"]:
        process_log.coded(warning)
    for skip in view["skipped"]:
        INFO_LINE(line(label("skipped"), skipped.line(skip)))
    INFO_LINE(line(label("effective"), f"{effective_view.entry_count(view['document'])} entries, {len(view['skipped'])} skipped"))


def discover_in_place(options, configuration, device, results, shipped, located_in=None):
    """Writes discovery/ and configuration/ straight into results; shipped is providers.bundled as the parse-only check read it; located_in
    collects the capture once the probe has named it."""
    located_in = [] if located_in is None else located_in
    discovery, configured = paths.RunTree(results).discovery.root, paths.RunTree(results).configuration.root
    if options.discovery in results_layout.REPLACING and discovery.exists():
        shutil.rmtree(discovery)
    discovery.mkdir(parents=True, exist_ok=True)

    INFO_LINE(line(label("config"), configuration))
    if device:
        started = time.monotonic()
        device.install(bundled.gradle_properties(shipped))
        elapsed("build and install", started)
        started, before = time.monotonic(), capture_files.stamped(discovery)
        build = build_versions.read(device, device.identity()["sdkInt"])
        capture, value = probe_store.verified(device, discovery, shipped, store(options), build) if options.discovery == "verify" else (None, None)
        if capture:
            capture, trial = capture_files.pair(capture)
        else:
            probe(device, discovery, reconnect.Reconnect.of(device, options), bundled.instrumentation_arguments(shipped))
            capture, trial = capture_files.added(discovery, before)
            if value:
                probe_store.keep(store(options), value, capture)
        located_in.append(capture)
        known = facts.gather(device, discovery, capture, build)
        written = gradle_runner.run(f"{capture} {trial} {configured} {configuration} --facts={known}", options.stacktrace, options.stream, main_class="ConfigureKt")
    else:
        reuse = " --reuse" if options.discovery == "reuse" else ""
        started, before = time.monotonic(), capture_files.stamped(discovery)
        try:
            written = gradle_runner.run(f"{discovery} {configured} {configuration}{reuse}", options.stacktrace, options.stream, main_class="ProbeKt",
                                        properties=bundled.gradle_properties(shipped))
        except BaseException:
            # ProbeKt probes and configures in one JVM: a refused configure still leaves the capture it added
            added = capture_files.stamped(discovery) - before
            if len(added) == 1:
                located_in.append(discovery / added.pop())
            raise
        capture, trial = capture_files.printed(written, discovery)
        located_in.append(capture)
        if reuse:
            capture_files.reprobed(before, capture)
    for path in written:
        process_log.data(WROTE, path)
    effective = paths.Configuration(configured).effective
    if not effective.is_file():
        raise CommandError(f"missing_file: {effective}")
    bundled.check_effective(effective, shipped)
    summary(effective)
    elapsed("discover and configure", started)
    return located(results, capture.name)


def store(options):
    return pathlib.Path(options.probe_store).expanduser().resolve()


@dataclass(frozen=True)
class Discovered:
    """A run's discovery folder, its effective.yaml, capture and trial, and the manifest's files of them (callers add to files)."""
    discovery: pathlib.Path
    effective: pathlib.Path
    capture: pathlib.Path
    trial: pathlib.Path | None
    files: dict


def located(results, capture_name):
    """By the name discover_in_place() returned: after a publish into a kept discovery/ the folder holds older captures too."""
    discovery, configured = paths.RunTree(results).discovery.root, paths.RunTree(results).configuration.root
    capture, trial = capture_files.pair(discovery / capture_name)
    effective = paths.Configuration(configured).effective
    files = {key: path for key, path in (("probe", capture), ("trial", trial), ("requirements", capture_files.requirements(capture)), ("inventory", paths.Configuration(configured).inventory),
                                         ("effective", effective), ("report", paths.Configuration(configured).report)) if path and path.is_file()}
    return Discovered(discovery, effective, capture, trial, files)


def seed_reuse(options, root, stage, suite=None):
    """--discovery reuse names no folder until the JVM's id is known; ProbeKt --reuse still decides whether the capture fits."""
    existing = paths.RunTree(results_layout.unit_folder(root, device_id(host_runtime(options)), suite)).discovery.root
    if existing.is_dir():
        results_layout.merge_folder(existing, paths.RunTree(stage).discovery.root)


def discover_staged(options, configuration, device, root, stage, shipped, suite=None, located_in=None):
    """Everything stays in stage; the caller publishes it."""
    if options.discovery == "reuse":
        seed_reuse(options, root, stage, suite)
    return discover_in_place(options, configuration, device, stage, shipped, located_in)


def keep_nothing(_effective, _capture, _target):
    return ()


def discover_published(options, configuration, device, root, shipped, kept=keep_nothing, suite=None):
    """A failed probe leaves nothing, a failed configure its stage under <unit>/failed/<stamp>/; from here on the folder has its real name and no
    manifest until the run ends. kept(effective, capture, folder) names the paths of the earlier unit the publish leaves in place."""
    with results_layout.staged(root) as stage:
        located_in = []
        try:
            found = discover_staged(options, configuration, device, root, stage, shipped, suite, located_in)
        except BaseException:
            # once the probe named its capture, the capture and the configure's report outlive the failure
            if located_in:
                results_layout.kept_failed(stage, results_layout.unit_folder(root, capture_id(located_in[0]), suite))
            raise
        results = results_layout.unit_folder(root, capture_id(found.capture), suite)
        results_layout.publish(stage, results, options.discovery, kept(found.effective, found.capture, results))
    results_layout.announce(results)
    return results, located(results, found.capture.name)


def host_runtime(options):
    return parse_yaml("\n".join(gradle_runner.run("", options.stacktrace, options.stream, main_class="RuntimeFieldsKt")), "RuntimeFieldsKt output")
