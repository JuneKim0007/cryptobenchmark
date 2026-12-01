"""codes.yaml, one row per code: its level and tier from its kind, its exit class, and its stops entry where it has one."""
import pytest

from cryptobench.shared.errors.glossary import CLASSES, codes
from cryptobench.shared.log import tiers
from cryptobench.shared.log.levels import KINDS, level_of
from cryptobench.shared.stop.codes import CODES, CODES_LIST

# a floor: the table is generated, so an unread glossary must not pass as no rows
assert {"missing_file", "interrupted", "not_on_device"} <= set(codes())
# both tiers a code may take are in use, and both are stored
assert {tiers.tier_of(code) for code in codes()} == {tiers.VERY_IMPORTANT, tiers.IMPORTANT} <= tiers.STORED


@pytest.mark.parametrize("code", list(codes()))
def test_each_code(code):
    entry = codes()[code]
    assert entry["kind"] in KINDS and level_of(code) == KINDS[entry["kind"]][0]
    assert tiers.tier_of(code) in {tiers.VERY_IMPORTANT, tiers.IMPORTANT}
    if "tier" in entry:
        assert entry["tier"] in tiers.STORED and entry["tier"] != KINDS[entry["kind"]][1]
    assert entry.get("class", "failed") in CLASSES and "exit" not in entry.get("stops", {})
    if "stops" in entry:
        stop = CODES[code]
        assert [c.code for c in CODES_LIST].count(code) == 1 and stop.next and (stop.fixed or stop.action in stop.allowed)
