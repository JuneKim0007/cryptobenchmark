"""reinit reads a role's lives per direction: a row's `use` says which direction needs it given, never which direction chooses it."""
import pytest

from cryptobench.shared.catalogue.algorithms import algorithms
from cryptobench.shared.catalogue.glossary import GlossaryError, direction_of, lives
from cryptobench.shared.catalogue.reinit import reinit
from cryptobench.shared.catalogue.views import view_for

PER_USE_ROLES = ("iv", "nonce")


def decrypt_marked():
    """Each entry a decrypt row marks: its reinit per operation."""
    marked = [e for e in algorithms().entries if any(r["name"] in PER_USE_ROLES and r.get("use") == "decrypt" for r in e.raw["required"])]
    return {e.id: {o: reinit(e.raw, o) for o in e.raw["operations"]["value"]} for e in marked}


# id, the read, its value, or GlossaryError's pattern as ("refused", pattern)
ROWS = [
    ("decrypt-row-entries", lambda: {frozenset(by_operation.items()) for by_operation in decrypt_marked().values()},
     {frozenset({"encrypt": "perUse", "decrypt": "never"}.items())}),
    *((f"lives-{role}", lambda role=role: (lives(role, "forward"), lives(role, "reverse")), expected)
      for role, expected in [("iv", ("perUse", "copied")), ("nonce", ("perUse", "copied")), ("secretKey", ("once", "once"))]),
    *((f"direction-{operation}", lambda operation=operation: direction_of(operation), direction)
      for operation, direction in [("encrypt", "forward"), ("wrap", "forward"), ("sign", "forward"), ("computeMac", "forward"), ("agree", "forward"),
                                   ("decrypt", "reverse"), ("unwrap", "reverse"), ("verify", "reverse")]),
    ("unknown-operation", lambda: reinit({"required": [], "optional": []}, "colour"), ("refused", "no value 'colour'")),
    *((f"{identifier}-{operation}", lambda identifier=identifier, operation=operation: reinit(view_for(identifier), operation), expected)
      for identifier, operation, expected in [
          ("Cipher|AES/CBC/PKCS5Padding", "encrypt", "perUse"), ("Cipher|AES/CBC/PKCS5Padding", "decrypt", "never"),
          ("Cipher|AES/ECB/PKCS5Padding", "encrypt", "never"), ("Mac|AES-GMAC", "computeMac", "perUse"), ("Mac|HmacSHA256", "computeMac", "never"),
          ("KeyAgreement|ECMQVWITHSHA256CKDF", "agree", "perUse"), ("KeyAgreement|ECDH", "agree", "never"), ("MessageDigest|SHA-256", "digest", "never"),
          ("Signature|SHA256withECDSA", "sign", "never"), ("Signature|SHA256withECDSA", "verify", "never")]),
    ("optional-row-counts", lambda: ([r for r in view_for("Cipher|ChaCha20")["required"] if r["name"] in PER_USE_ROLES],
                                     reinit(view_for("Cipher|ChaCha20"), "encrypt")), ([], "perUse")),
    ("build-rows-decide", lambda: reinit(view_for("Cipher|AES/CBC/NoPadding", "BC @ jdk-25"), "encrypt"), "perUse"),
]


@pytest.mark.parametrize("read, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_reinit(read, expected):
    if isinstance(expected, tuple) and expected[0] == "refused":
        with pytest.raises(GlossaryError, match=expected[1]):
            read()
    else:
        assert read() == expected
