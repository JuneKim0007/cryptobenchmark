"""A name a person moves out of `unidentified` into a family is identified from then on: no model call, no key evidence."""
import shutil

import pytest
import yaml
from testkit.files import yaml_file

from cryptobench.shared.catalogue import groups as groups_module
from cryptobench.shared.catalogue.algorithms import DIRECTORY, load as load_catalogues
from cryptobench.shared.catalogue.families import UNIDENTIFIED, Families
from cryptobench.shared.catalogue.groups import CATALOG, GroupsError, load
from cryptobench.shared.catalogue.names import CATALOG as NAMES_CATALOG, Names
from perfrepair.catalog.screening import Screening
from perfrepair.data_handler.inbound.probe import Probe
from perfrepair.grouping.build.items import build
from perfrepair.probe import identified as identified_module
from perfrepair.probe.identified import identified
from perfrepair.screen.groups import code_groups
from perfrepair.screen.stage import screen_items

NAME, ID = "MOVED-ALG", "Cipher|MOVED-ALG"
FAMILIES = Families.load()
PROBE = Probe({"providers": [{"name": "P", "precedence": 1, "services": [{"type": "Cipher", "algorithm": NAME}]}]})
# no key evidence: the trial failed and the service declares no key format
TRIAL = {"services": [{"provider": "P", "type": "Cipher", "algorithm": NAME, "instantiates": True,
                       "defaultRun": {"works": False, "error": "no provider generates it"}}]}


def copies(tmp_path):
    """Copies of the names and catalogues; the names copy holds the name, which no catalogue builds yet."""
    names = yaml.safe_load(NAMES_CATALOG.read_text())
    names["spellings"]["Cipher"][NAME] = []
    shutil.copytree(DIRECTORY, tmp_path / "algorithms")
    names_path = tmp_path / "algorithms" / NAMES_CATALOG.name
    yaml_file(names_path, names)
    return Names.load(names_path)


def _catalog(tmp_path, family: str, entry: dict | None):
    doc = yaml.safe_load(CATALOG.read_text())
    if family == UNIDENTIFIED:
        doc["groups"][family]["algorithms"].append(ID)
    path = tmp_path / f"groups-{family}.yaml"
    yaml_file(path, doc)
    if entry is not None:
        file = tmp_path / "algorithms" / f"{family}_catalogue.yaml"
        catalogue = yaml.safe_load(file.read_text())
        catalogue["algorithms"][ID] = entry
        yaml_file(file, catalogue)
    return load(path, FAMILIES, _names(tmp_path), load_catalogues(tmp_path / "algorithms", FAMILIES))


def _names(tmp_path) -> Names:
    return Names.load(tmp_path / "algorithms" / NAMES_CATALOG.name)


ENTRY = {"required": [], "optional": [], "conditions": {}, "lifecycle": {"reset": {"forward": {"value": "afterInit", "source": "inferred"}, "reverse": {"value": "afterInit", "source": "inferred"}}}, "operations": {"value": ["encrypt", "decrypt"], "source": "inferred"}, "sourcedOnly": [], "providers": {},
         "contract": {"key": "app", "input": {"passwordBased": False, "wrap": False},
                      "output": {"base": "MOVED", "mode": "ECB", "padding": "NOPADDING"}}}


def _run(catalog, names, monkeypatch):
    monkeypatch.setattr(identified_module, "group_catalog", lambda: catalog)
    monkeypatch.setattr(groups_module, "group_catalog", lambda: catalog)
    items, profiles = build(PROBE, names, TRIAL, FAMILIES, catalog=catalog)
    verdicts = screen_items(Screening.load(names=names), names, items, profiles)
    return items[0], profiles, verdicts


def packaged(tmp_path):
    return load(CATALOG, FAMILIES, Names.load()), Names.load()


def held_in(family, entry):
    def make(tmp_path):
        names = copies(tmp_path)
        return _catalog(tmp_path, family, entry), names
    return make


# id, the catalogs (given tmp_path) -> the item's family, key kind and its source, whether it is identified, and its code groups
@pytest.mark.parametrize("catalogs, read", [
    pytest.param(packaged, (UNIDENTIFIED, "unknown", "none", False, None), id="a-name-in-no-list-and-without-evidence-is-unidentified-and-asked"),
    pytest.param(held_in(UNIDENTIFIED, None), (UNIDENTIFIED, "unknown", "catalogue", False, None), id="a-name-held-in-unidentified-stays-there"),
    pytest.param(held_in("cipher.secret", ENTRY), ("cipher.secret", "secret", "catalogue", True, {"cipher-s-moved-alg": [1]}),
                 id="moved-out-of-unidentified-it-is-identified-without-a-model"),
])
def test_identified(tmp_path, monkeypatch, catalogs, read):
    catalog, names = catalogs(tmp_path)
    item, profiles, verdicts = _run(catalog, names, monkeypatch)
    groups = {k: g.members for k, g in code_groups([item], verdicts, profiles).items()} if identified(item, verdicts) else None
    assert (item.family, profiles[item.id].keyKind, profiles[item.id].keyKindFrom, identified(item, verdicts), groups) == read


def in_a_family_and_unidentified(tmp_path):
    doc = yaml.safe_load(CATALOG.read_text())
    doc["groups"][UNIDENTIFIED]["algorithms"].append("MessageDigest|MD5")
    load(yaml_file(tmp_path / "groups.yaml", doc))


@pytest.mark.parametrize("make, line", [
    pytest.param(lambda t: load(CATALOG, FAMILIES, copies(t)), "groups_invalid: Cipher|MOVED-ALG: names-file canonical with no catalogue entry, not in unidentified",
                  id="a-names-file-canonical-with-no-entry-and-not-unidentified"),
    pytest.param(in_a_family_and_unidentified, "groups_invalid: MESSAGEDIGEST|MD5: listed in a family and in unidentified", id="one-id-in-a-family-and-in-unidentified"),
])
def test_refused(tmp_path, make, line):
    with pytest.raises(GroupsError) as e:
        make(tmp_path)
    assert str(e.value).replace(str(tmp_path), "{tmp}") == line


def test_the_group_exists_and_holds_nothing_for_now():
    assert load(CATALOG).unidentified == ()
    assert yaml.safe_load(CATALOG.read_text())["groups"][UNIDENTIFIED] == {"exemplars": [], "algorithms": []}
