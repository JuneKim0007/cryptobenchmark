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
from cryptobench.shared.catalogue import identified
from cryptobench.shared.document.document import parse_yaml, read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.errors.coded import code_in
from cryptobench.shared.log.crypto_log import INFO_LINE, process_log


def summary(effective):
    """The one logger of config's warnings and skips (from report.yaml, each with its code), then config_summary."""
    view = effective_view.read(effective)
    for warning in view["warnings"]:
        process_log.coded(warning)
    for skip in view["skipped"]:
        head = " ".join(str(skip.get(key) or "*") for key in ("provider", "type", "name"))
        process_log.coded(": ".join([skip.get("code") or "skipped", head] + [str(p) for p in (skip.get("caseId"), skip.get("reason")) if p]))
    skips, warns = skipped.counts(s.get("code") or "skipped" for s in view["skipped"]), skipped.counts(code_in(w) or "uncoded" for w in view["warnings"])
    process_log.coded(f"config_summary: {effective_view.entry_count(view['document'])} entries, {len(view['skipped'])} skipped"
                      + (f" ({skips})" if skips else "") + f", {len(view['warnings'])} warnings" + (f" ({warns})" if warns else ""))


def discover_in_place(options, configuration, device, results, shipped):
    """Writes discovery/ and configuration/ straight into results; shipped is providers.bundled as the parse-only check read it."""
    discovery, configured = paths.RunTree(results).discovery.root, paths.RunTree(results).configuration.root
    if options.discovery in results_layout.REPLACING and discovery.exists():
        shutil.rmtree(discovery)
    discovery.mkdir(parents=True, exist_ok=True)
    INFO_LINE(line(label("config"), configuration))
    if device:
        started = time.monotonic()
        device.install(bundled.gradle_properties(shipped))
        elapsed("build and install", started)
    started = time.monotonic()
    probed = _probe_on_device if device else _probe_on_host
    written, capture = probed(options, configuration, device, discovery, configured, shipped)
    for path in written:
        process_log.data(WROTE, path)
    effective = paths.Configuration(configured).effective
    if not effective.is_file():
        raise CommandError(f"missing_file: {effective}")
    bundled.check_effective(effective, shipped)
    counted(capture, effective, discovery)
    summary(effective)
    elapsed("discover and configure", started)
    return located(results, capture.name)


def _probe_on_device(options, configuration, device, discovery, configured, shipped):
    """The capture probed (or verified from the probe store), then ConfigureKt; (written, capture)."""
    before = capture_files.stamped(discovery)
    build = build_versions.read(device, device.identity()["sdkInt"])
    capture, value = probe_store.verified(device, discovery, shipped, store(options), build) if options.discovery == "verify" else (None, None)
    if capture:
        capture, trial = capture_files.pair(capture)
    else:
        probe(device, discovery, reconnect.Reconnect.of(device, options), bundled.instrumentation_arguments(shipped))
        capture, trial = capture_files.added(discovery, before)
        if value:
            probe_store.keep(store(options), value, capture)
    known = facts.gather(device, discovery, capture, build)
    return gradle_runner.run(f"{capture} {trial} {configured} {configuration} --facts={known}", options.stacktrace, options.stream,
                             main_class="ConfigureKt"), capture


def _probe_on_host(options, configuration, _device, discovery, configured, shipped):
    """ProbeKt probes (or reuses) and trials in the host JVM, then ConfigureKt --host as on a device; (written, the capture ProbeKt names)."""
    reuse = " --reuse" if options.discovery == "reuse" else ""
    probed = gradle_runner.run(f"{discovery} {configuration}{reuse}", options.stacktrace, options.stream, main_class="ProbeKt",
                               properties=bundled.gradle_properties(shipped))
    capture, trial = capture_files.printed(probed, discovery)
    configured.mkdir(parents=True, exist_ok=True)
    return probed + gradle_runner.run(f"{capture} {trial} {configured} {configuration} --host", options.stacktrace, options.stream,
                                      main_class="ConfigureKt", properties=bundled.gradle_properties(shipped)), capture


def counted(capture, effective, discovery):
    """probe_counted from the capture; catalogue_identified from the effective entries, those no catalogue names in unidentified.yaml."""
    providers = read_yaml(capture).get("providers") or []
    bundled_ones = [f"{p.get('name')} {p.get('version')}" for p in providers if p.get("origin") == "bundled"]
    process_log.coded(f"probe_counted: {len(providers)} providers ({len(bundled_ones)} bundled" + (f": {', '.join(bundled_ones)}" if bundled_ones else "")
                      + f"), {sum(len(p.get('services') or []) for p in providers)} services")
    found, unknown = identified.split(read_yaml(effective))
    path = paths.Discovery(discovery).unidentified
    write_text(path, dump_yaml({"schemaVersion": identified.UNIDENTIFIED_DOC.version, "entries": unknown}))
    process_log.coded(f"catalogue_identified: {len(found)} identified, {len(unknown)} not in catalogues; listed in {path}")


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
    files = {key: path for key, path in (("probe", capture), ("trial", trial), ("requirements", capture_files.requirements(capture)),
                                         ("unidentified", paths.Discovery(discovery).unidentified), ("inventory", paths.Configuration(configured).inventory),
                                         ("effective", effective), ("report", paths.Configuration(configured).report)) if path and path.is_file()}
    return Discovered(discovery, effective, capture, trial, files)


def seed_reuse(options, root, stage, suite=None):
    """--discovery reuse names no folder until the JVM's id is known; ProbeKt --reuse still decides whether the capture fits."""
    existing = paths.RunTree(results_layout.unit_folder(root, device_id(host_runtime(options)), suite)).discovery.root
    if existing.is_dir():
        results_layout.merge_folder(existing, paths.RunTree(stage).discovery.root)


def discover_staged(options, configuration, device, root, stage, shipped, suite=None):
    """Everything stays in stage; the caller publishes it."""
    if options.discovery == "reuse":
        seed_reuse(options, root, stage, suite)
    return discover_in_place(options, configuration, device, stage, shipped)


def keep_nothing(_effective, _capture, _target):
    return ()


def discover_published(options, configuration, device, root, shipped, kept=keep_nothing, suite=None):
    """A failed probe leaves nothing, a failed configure its stage under <unit>/failed/<stamp>/; from here on the folder has its real name and no
    manifest until the run ends. kept(effective, capture, folder) names the paths of the earlier unit the publish leaves in place."""
    with results_layout.staged(root) as stage:
        if options.discovery == "reuse":
            seed_reuse(options, root, stage, suite)
        before = capture_files.stamped(paths.RunTree(stage).discovery.root)
        try:
            found = discover_in_place(options, configuration, device, stage, shipped)
        except BaseException:
            # a probe that pulled a capture keeps its stage, whatever fails next
            if pulled := capture_files.added_one(paths.RunTree(stage).discovery.root, before):
                results_layout.kept_failed(stage, results_layout.unit_folder(root, capture_id(pulled), suite))
            raise
        results = results_layout.unit_folder(root, capture_id(found.capture), suite)
        results_layout.publish(stage, results, options.discovery, kept(found.effective, found.capture, results))
    results_layout.announce(results)
    return results, located(results, found.capture.name)


def host_runtime(options):
    return parse_yaml("\n".join(gradle_runner.run("", options.stacktrace, options.stream, main_class="RuntimeFieldsKt")), "RuntimeFieldsKt output")
