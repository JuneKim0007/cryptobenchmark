import re
from functools import cache
from pathlib import Path

import pytest

from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.names import Names
from perfrepair.data_handler.inbound.probe import Probe
from perfrepair.dto.grouping_items import KEY_APP_HELD, KEY_PROVIDER_HELD, KEY_UNKNOWN
from cryptobench.shared.document.versioned import read_document
from perfrepair.grouping.build.items import build
from perfrepair.grouping.build.key_contract import key_contract

ROOT = Path(__file__).parents[1] / "fixtures" / "runtimes"
# a generator's contract is its trial's, and these trials predate keyFormat: every generator is unknown
EXPECTED = {
    "android36": {KEY_APP_HELD: 63, KEY_PROVIDER_HELD: 38, KEY_UNKNOWN: 67},
    "jdk17": {KEY_APP_HELD: 101, KEY_PROVIDER_HELD: 0, KEY_UNKNOWN: 92},
    "jdk21": {KEY_APP_HELD: 103, KEY_PROVIDER_HELD: 0, KEY_UNKNOWN: 97},
    "jdk25": {KEY_APP_HELD: 103, KEY_PROVIDER_HELD: 0, KEY_UNKNOWN: 111},
}


@cache
def contracts(runtime):
    probe = Probe(read_document(ROOT / runtime / "probe.yaml"))
    items, profiles = build(probe, probe.names(Names.load()), read_document(ROOT / runtime / "trial.yaml"),
                            Families.load())
    return {i.qualified: profiles[i.id].keyContract for i in items}


@pytest.mark.parametrize("formats,classes,want", [
    (("RAW",), (), KEY_APP_HELD),
    (("PKCS#8", "X.509"), (), KEY_APP_HELD),
    (("RAW",), ("vendor.Handle",), KEY_APP_HELD),
    ((), ("java.security.interfaces.RSAPrivateKey",), KEY_APP_HELD),
    ((), ("javax.crypto.SecretKey",), KEY_APP_HELD),
    ((), ("vendor.RsaKey", "java.security.interfaces.RSAPrivateKey"), KEY_APP_HELD),
    ((), ("vendor.Handle",), KEY_PROVIDER_HELD),
    ((), (), KEY_UNKNOWN),
])
def test_the_rule(formats, classes, want):
    assert key_contract(formats, classes) == want


# no jdk item is provider-held: their KEY_PROVIDER_HELD count is 0
@pytest.mark.parametrize("runtime", sorted(EXPECTED))
def test_the_counts_per_runtime_are_pinned(runtime):
    seen = list(contracts(runtime).values())
    assert {c: seen.count(c) for c in EXPECTED[runtime]} == EXPECTED[runtime]


def readable(text):
    return re.sub(r"[|/ ]+", "-", text)


TWINS = [("Cipher", "AES/GCM/NoPadding"), ("Cipher", "AES/CBC/NoPadding"), ("Mac", "HmacSHA256"),
         ("Cipher", "RSA/ECB/OAEPWithSHA-256AndMGF1Padding"), ("Signature", "SHA256withRSA")]


# id, a runtime and an item's qualified name -> its key contract
@pytest.mark.parametrize("runtime, qualified, contract", [
    *(pytest.param("android36", f"{e}|{n}|{p}", c, id=readable(f"twin {e} {n} {p}")) for e, n in TWINS
      for p, c in (("AndroidOpenSSL", KEY_APP_HELD), ("AndroidKeyStoreBCWorkaround", KEY_PROVIDER_HELD))),
    pytest.param("android36", "Cipher|AES|BC", KEY_APP_HELD, id="a-registered-key-store-is-not-evidence"),
    pytest.param("android36", "Cipher|DES|BC", KEY_UNKNOWN, id="no-attribute-is-unknown"),
    pytest.param("android36", "KeyAgreement|ECDH|AndroidKeyStore", KEY_UNKNOWN, id="a-key-store-agreement-is-unknown"),
    *(pytest.param(r, q, c, id=readable(f"{r} {q}")) for r in ("jdk17", "jdk21", "jdk25") for q, c in (
        ("Cipher|AES/GCM/NoPadding|SunJCE", KEY_APP_HELD), ("Signature|SHA256withRSA|SunRsaSign", KEY_APP_HELD),
        ("MessageDigest|SHA-256|SUN", KEY_UNKNOWN))),
])
def test_item_contract(runtime, qualified, contract):
    assert contracts(runtime)[qualified] == contract
