"""A discovery published: staged into a temporary folder, then moved under its device id; a reuse seeded from the kept unit."""
from cryptobench.shared import paths
from cryptobench.shared.device.identity import capture_id, device_id
from cryptobench.shared.results import layout as results_layout
from cryptobench.stages.discovery import discover
from cryptobench.stages.discovery.probe import files as capture_files
from cryptobench.stages.discovery.probe.files import located


def seed_reuse(options, root, stage, suite=None):
    """--discovery reuse names no folder until the JVM's id is known; ProbeKt --reuse still decides whether the capture fits."""
    existing = paths.RunTree(results_layout.unit_folder(root, device_id(discover.host_runtime(options)), suite)).discovery.root
    if existing.is_dir():
        results_layout.merge_folder(existing, paths.RunTree(stage).discovery.root)


def discover_staged(options, configuration, device, root, stage, shipped, suite=None):
    """Everything stays in stage; the caller publishes it."""
    if options.discovery == "reuse":
        seed_reuse(options, root, stage, suite)
    return discover.discover_in_place(options, configuration, device, stage, shipped)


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
            found = discover.discover_in_place(options, configuration, device, stage, shipped)
        except BaseException:
            # a probe that pulled a capture keeps its stage, whatever fails next
            if pulled := capture_files.added_one(paths.RunTree(stage).discovery.root, before):
                results_layout.kept_failed(stage, results_layout.unit_folder(root, capture_id(pulled), suite))
            raise
        results = results_layout.unit_folder(root, capture_id(found.capture), suite)
        results_layout.publish(stage, results, options.discovery, kept(found.effective, found.capture, results))
    results_layout.announce(results)
    return results, located(results, found.capture.name)
