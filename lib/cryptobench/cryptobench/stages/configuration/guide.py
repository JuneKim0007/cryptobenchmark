"""After effective.yaml says what runs: picks exactly those items from the implementation guide, beside it, for preparation."""

from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared import paths
from cryptobench.shared.catalogue.guide_items import guide_items
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.device.capture import platform, read_runtime
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text


def fallbacks(document):
    """One line per provider the guide has no exact build for, whatever number of items it has here."""
    used = {}
    for provider, types in document["items"].items():
        for names in types.values():
            for item in names.values():
                if not item.get("exactBuild"):
                    used[provider] = item.get("build")
    return [f"guide_build_fallback: {provider} has no row of its own for this build; using {build}" for provider, build in used.items()]


def write(effective, capture):
    runtime = read_runtime(capture)
    document = guide_items(read_yaml(effective), platform(runtime))
    for line in fallbacks(document):
        process_log.coded(line)
    written = paths.Configuration.holding(effective).guide
    return write_text(written, dump_yaml(document))
