"""The one identified test's alias policy: a device alias the catalog names otherwise is reported; the catalog's name wins."""
import pytest

from cryptobench.shared.catalogue.names import Names
from perfrepair.data_handler.inbound.probe import Probe
from perfrepair.probe.identified import alias_conflicts

PBE = "PBEWithHmacSHA1AndAES_128"
PROBE = Probe({"providers": [{"name": "P1", "services": [
    {"type": "Cipher", "algorithm": "AES/CBC/PKCS5Padding", "aliases": [PBE, "AESCBCNEW"], "attributes": {}}]}]})


def probed():
    names = PROBE.names(Names.load())
    return (alias_conflicts(names), names.canonical("Cipher", PBE.upper()).name, names.canonical("Cipher", "AESCBCNEW").name)


@pytest.mark.parametrize("read, value", [
    (probed, ([(f"Cipher|{PBE.upper()}", f"catalog says {PBE}; P1 says AES/CBC/PKCS5Padding")], PBE, "AES/CBC/PKCS5Padding")),
    (lambda: alias_conflicts(Names.load()), []),
], ids=["a-device-alias-named-otherwise-reported-catalog-name-wins", "no-probe-no-conflict"])
def test_alias(read, value):
    assert read() == value
