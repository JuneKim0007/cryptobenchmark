"""provider_builds.nearest over the contract cases :document's CatalogueOverlays.build reads too, and the artifact cases only Python has yet."""
import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.catalogue.provider_builds import ProviderBuilds


def cases(name):
    document = yaml.safe_load((paths.repo().contract_catalogue / name).read_text())
    builds = ProviderBuilds({key: {"name": key.split(" @ ")[0]} for key in document["builds"]})
    return [pytest.param(builds, case, id=case["id"]) for case in document["cases"]]


@pytest.mark.parametrize("builds, case", cases("provider-build-cases.yaml") + cases("provider-build-artifact-cases.yaml"))
def test_the_build_a_provider_takes(builds, case):
    build, exact = builds.nearest(case["provider"], case["platform"], case.get("artifact"))
    exactly = {f"{case['provider']} @ {case['platform']}", f"{case['provider']} @ {case.get('artifact')}"}
    assert (build, exact) == (case["build"], build in exactly)
