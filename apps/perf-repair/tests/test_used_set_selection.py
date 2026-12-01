from pathlib import Path

import pytest
import yaml

from cryptobench.shared.paths import RunTree
from perfrepair.device.selection import UNKNOWN, bundled_named, exclusions, lacking, section, write_config
from perfrepair.dto.device import DeviceRecord
from cryptobench.shared.catalogue.grouping import Item
from perfrepair.dto.screen import Verdict

ITEMS = [Item(1, "TypeD", "H-1", "P1", "digest.none"), Item(2, "TypeD", "H1", "P1", "digest.none"),
         Item(3, "TypeD", "H2", "P1", "digest.none"), Item(4, "TypeD", "H1", "P2", "digest.none")]
VERDICTS = {1: Verdict("accepted", "r", canonical="H-1"), 2: Verdict("accepted", "r", canonical="H-1"),
            3: Verdict("accepted", "r", canonical="H-2"), 4: Verdict("accepted", "r", canonical="H-1")}


def record(items=None):
    return DeviceRecord("d", "host", {}, {"config": "base"}, "m", {}, section("gen", frozenset(items)) if items else {})


def test_an_excluded_spelling_of_a_kept_canonical_name_stays_and_other_providers_go():
    rules = exclusions(ITEMS, VERDICTS, frozenset({"TypeD|H-1|P1"}))
    assert rules == [{"provider": "P1", "type": "TypeD", "name": "H2"}, {"provider": "P2", "type": "TypeD", "name": "H1"}]


# id, the providers the app bundles and the items its sites name -> the bundled items counted as named
@pytest.mark.parametrize("providers, named, counted", [
    pytest.param({"P2", "P1"}, [ITEMS[0]], {"TypeD|H-1|P1", "TypeD|H1|P1", "TypeD|H1|P2"}, id="every-spelling-of-a-named-algorithm"),
    pytest.param({"P2"}, [ITEMS[2]], frozenset(), id="a-site-naming-another-algorithm"),
])
def test_bundled_named(providers, named, counted):
    assert bundled_named(ITEMS, VERDICTS, frozenset(providers), named) == counted


# id, the device record (None: none), the manifest's config and the base's -> the items the base run lacks (None: nothing)
@pytest.mark.parametrize("device, config, base, lacks", [
    pytest.param(record({"a", "b"}), "gen", "base", None, id="a-used-set-that-grew-reruns-nothing"),
    pytest.param(record(), "base", "base", None, id="no-section-measured-everything"),
    pytest.param(None, "gen", "base", UNKNOWN, id="no-record-of-another-config-is-unknown"),
])
def test_lacking(device, config, base, lacks):
    assert lacking(device, config, base) == lacks


def test_the_used_set_adds_an_include_per_item_the_test_set_lacks_in_the_declared_spelling(tmp_path):
    base = tmp_path / "global.yaml"
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\ninclude: [{type: T, name: A}]\noverrides: [{match: {type: T}, set: {keySizes: [1]}}]\n")
    base.write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\n")
    adds = [{"provider": "P", "type": "T", "name": "A"}, {"provider": "P", "type": "K", "name": "hMacX"}]
    doc = yaml.safe_load(write_config(base, tmp_path, [], adds).read_text())
    added = yaml.safe_load(Path(doc["selection"]["testSet"]).read_text())
    assert Path(doc["selection"]["testSet"]) == RunTree(tmp_path).used_test_set
    assert added["include"] == [{"type": "T", "name": "A"}, *adds] and added["overrides"][0]["set"] == {"keySizes": [1]}
    assert "hMacX" not in (tmp_path / "set.yaml").read_text()


def test_an_empty_include_already_plans_everything_so_nothing_is_added(tmp_path):
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / "global.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\n")
    doc = yaml.safe_load(write_config(tmp_path / "global.yaml", tmp_path, [], [{"provider": "P", "type": "T", "name": "A"}]).read_text())
    assert doc["selection"]["testSet"] == str(tmp_path / "set.yaml")


def test_the_generated_config_keeps_the_base_and_its_test_set_where_kotlin_finds_it(tmp_path):
    base = tmp_path / "conf" / "global.yaml"
    base.parent.mkdir()
    base.write_text("schemaVersion: 1\nselection: {testSet: sets/x.yaml, exclude: [{type: T}]}\n"
                    "providers: {bundled: [{artifact: 'g:a:1', create: A}]}\nrun: {seed: 3}\n")
    path = write_config(base, tmp_path, [{"provider": "P", "type": "T", "name": "N"}])
    doc = yaml.safe_load(path.read_text())
    assert path == RunTree(tmp_path).used_config and doc["providers"] == {"bundled": [{"artifact": "g:a:1", "create": "A"}]}
    assert doc["run"] == {"seed": 3} and doc["selection"]["testSet"] == str(base.parent / "sets/x.yaml")
    assert doc["selection"]["exclude"] == [{"type": "T"}, {"provider": "P", "type": "T", "name": "N"}]


def test_a_dotdot_test_set_is_joined_unresolved_as_kotlins_beside_authored(tmp_path):
    base = tmp_path / "conf" / "global.yaml"
    base.parent.mkdir()
    base.write_text("schemaVersion: 1\nselection: {testSet: ../sets/x.yaml}\n")
    doc = yaml.safe_load(write_config(base, tmp_path, []).read_text())
    assert doc["selection"]["testSet"] == f"{base.parent}/../sets/x.yaml"
