"""What the guide reads for a device: its platform (a device's android-N, a host's jdk-N), one fallback line per provider without a row of
its own, and a key made inside its provider from the catalogue's keystore block, else refused. The build chosen per platform is
tests/contracts/catalogue/provider-build-cases.yaml."""
import pytest

from cryptobench.shared.catalogue.guide_items import guide_items
from cryptobench.shared.device.capture import platform
from cryptobench.stages.configuration import guide

FALLBACK = {"build": "P @ android-36", "exactBuild": False}
EFFECTIVE = {"providers": {"AndroidKeyStore": {"KeyGenerator": {"AES": {}, "HmacSHA256": {}}, "KeyPairGenerator": {"EC@sb": {}}},
                           "BC": {"KeyGenerator": {"AES": {}}}}}


def items():
    return guide_items(EFFECTIVE, "android-36")["items"]


# id, the read, its value
ROWS = [
    ("platform-device", lambda: platform({"sdkInt": 37, "javaVersion": "0"}), "android-37"),
    ("platform-host", lambda: platform({"javaVersion": "25.0.1"}), "jdk-25"),
    ("platform-unknown", lambda: platform({}), None),
    ("fallback-once-per-provider", lambda: guide.fallbacks({"items": {"P": {"Cipher": {"A": FALLBACK, "B": FALLBACK}},
                                                                     "Q": {"Mac": {"M": {"build": "Q @ android-37", "exactBuild": True}}}}}),
     ["guide_build_fallback: P has no row of its own for this build; using P @ android-36"]),
    ("keystore-secret-key-block", lambda: items()["AndroidKeyStore"]["KeyGenerator"]["AES"]["keystore"],
     {"purposes": ["ENCRYPT", "DECRYPT"], "blockModes": ["GCM", "CBC", "CTR"], "encryptionPaddings": ["NoPadding", "PKCS7Padding"]}),
    ("keystore-pair-block", lambda: items()["AndroidKeyStore"]["KeyPairGenerator"]["EC"]["keystore"], {"purposes": ["SIGN", "VERIFY"], "digests": ["SHA-256"]}),
    ("keystore-no-block-refused", lambda: items()["AndroidKeyStore"]["KeyGenerator"]["HmacSHA256"]["refused"].split(":")[0], "key_inside_provider"),
    ("outside-keystore-no-block", lambda: "keystore" in items()["BC"]["KeyGenerator"]["AES"], False),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_guide_reads(read, value):
    assert read() == value
