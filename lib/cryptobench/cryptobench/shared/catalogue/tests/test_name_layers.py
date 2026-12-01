"""tests/contracts/catalogue/name-layers-cases.yaml (Kotlin's CaptureLayerTest reads it too): the capture's aliases over the names file
give the same conflicts in any row order and the same lookups; no capture is the base names file."""
import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.catalogue.name_layers import ServiceSpellings, merged
from cryptobench.shared.catalogue.names import Canonical, Names, NamesError

CASES = yaml.safe_load((paths.repo().contract_catalogue / "name-layers-cases.yaml").read_text())
ROWS = [ServiceSpellings(r["provider"], r["type"], r["algorithm"], tuple(r["aliases"])) for r in CASES["capture"]]
CONFLICTS = {(c["type"], c["alias"]): c["why"] for c in CASES["conflicts"]}

# id, merged's capture arguments, the lookup case (None: the merge's conflicts)
TABLE = [
    ("conflicts-capture-order", (ROWS,), None),
    ("conflicts-reversed", (ROWS[::-1],), None),
    ("base-no-capture", (), None),
    ("base-empty-capture", ([],), None),
    *((f"lookup-{c['type']}:{c['name']}", (ROWS,), c) for c in CASES["lookups"]),
]


@pytest.mark.parametrize("capture, case", [pytest.param(*row[1:], id=row[0]) for row in TABLE])
def test_name_layers(capture, case):
    base = Names.load()
    layered = merged(base, *capture)
    if case is None:
        assert (layered.conflicts, layered == base) == ((CONFLICTS, False) if capture and capture[0] else ({}, True))
        return
    if "refused" in case:
        with pytest.raises(NamesError) as refused:
            layered.canonical(case["type"], case["name"])
        assert str(refused.value) == case["refused"]
    else:
        want = case["canonical"]
        assert layered.canonical(case["type"], case["name"]) == Canonical(want["name"], want["keySize"], want["known"])
    assert layered.key_or_spelling(case["type"], case["name"]) == tuple(case["key"])
