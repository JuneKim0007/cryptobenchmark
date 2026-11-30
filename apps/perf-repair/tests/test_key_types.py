"""A spelling's key type comes from its catalogue entry as every build of the provider gives it; no entry, or builds that disagree, give
none. tests/contracts/catalogue/key-types.yaml holds the rows Kotlin's KeyTypeContractTest reads too."""
import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.catalogue.algorithms import Algorithms, Entry, algorithms
from cryptobench.shared.catalogue.key_types import entry_of, key_type, same_key_type
from cryptobench.shared.catalogue.provider_builds import ProviderBuilds

PBE = "PBEWithHmacSHA256AndAES_128"
SHARED = yaml.safe_load((paths.repo().contract_catalogue / "key-types.yaml").read_text())["cases"]


def disagreeing(provider):
    """Two builds of P, only the newer stating the key type."""
    entry = entry_of("Cipher", PBE)
    builds = ProviderBuilds({"P @ android-26": {"name": "P"}, "P @ android-30": {"name": "P"}})
    catalogue = Algorithms((Entry(entry.id, entry.family, {**entry.raw, "providers": {"P @ android-30": {"key.type": "AES"}}}),), algorithms().common)
    return key_type("Cipher", PBE, provider, catalogue=catalogue, builds=builds)


# id, the read, its value
ROWS = [
    *((f"shared-{c['type']}:{c['name']}@{c['provider']}", lambda c=c: key_type(c["type"], c["name"], c["provider"]), c["keyType"]) for c in SHARED),
    ("entry-of-a-spelling", lambda: entry_of("Cipher", "aes/gcm/nopadding").id, "Cipher|AES/GCM/NoPadding"),
    ("entry-of-nothing", lambda: entry_of("Cipher", "NoSuchCipher/X/Y"), None),
    ("no-provider-the-base-entry", lambda: key_type("Cipher", PBE), PBE),
    ("unknown-provider-the-base-entry", lambda: key_type("Mac", "HmacSHA256", "NoSuchProvider"), "HMAC"),
    ("no-entry-none", lambda: key_type("Cipher", "NoSuchCipher/X/Y", "BC"), None),
    ("builds-disagree-none", lambda: disagreeing("P"), None),
    ("one-build-its-own", lambda: disagreeing("P @ android-30"), "AES"),
    *((f"same-{a}-{b}", lambda a=a, b=b: same_key_type(a, b), same)
      for a, b, same in [("HmacSHA256", "HMAC", True), ("ec", "EC", True), ("CHACHA", "ChaCha20", False), ("RSASSA-PSS", "RSA", False)]),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_key_types(read, value):
    assert read() == value
