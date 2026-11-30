import pytest
from grouping_data import BENCHMARK, FAMILIES, INVENTORY, NAMES, PREPARED, PROBE, TRIAL

from cryptobench.shared.paths import GroupingTree
from cryptobench.shared.catalogue.grouping import items_document, profiles_document
from cryptobench.shared.document.json_dump import write_json
from perfrepair.grouping.build.items import build


@pytest.fixture
def paths(tmp_path):
    items, profiles = build(PROBE, NAMES, TRIAL, FAMILIES, INVENTORY, PREPARED, BENCHMARK)
    p = GroupingTree(tmp_path)
    p.root.mkdir()
    write_json(p.items, items_document(items))
    write_json(p.profiles, profiles_document(profiles))
    return p
