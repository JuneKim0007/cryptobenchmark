"""Screening: one table of verdicts (engine type, name, provider, target sdk -> status and what it cites), the screen validators against a
hand edit, the build's screen.json, refused targets and the platform gate on a recorded verdict."""
import json
from dataclasses import replace

import pytest

from cryptobench.shared.catalogue.grouping import Item, read_items
from cryptobench.shared.catalogue.names import Names
from helpers import CATALOG
from perfrepair.catalog.screening import Screening
from perfrepair.dto.screen import Verdict, read_screen, refused_target, screen_document
from perfrepair.screen.handler import ScreeningHandler
from perfrepair.validation.screen import _verdict_problems, validate_screen, validate_screen_document

NAMES = Names.load()
HANDLER = ScreeningHandler(Screening.load(names=NAMES), NAMES)
UNLISTED = {"status": "unknown", "reason": "no screening row", "source": None}


def cited(status, ending):
    return {"status": status, "cites": ending}


# id, engine type, name, provider, the app's target sdk, the verdict's fields (cites: what its source ends with; cites_in: holds)
VERDICTS = [
    *[(f"{t}-{n}", t, n, "P", None, {"status": s}) for t, n, s in (
        ("MessageDigest", "MD5", "broken"), ("MessageDigest", "SHA-256", "accepted"), ("MessageDigest", "sha256", "accepted"),
        ("MessageDigest", "SHA", "broken"), ("Signature", "SHA256WithRSA", "accepted"), ("Signature", "SHA1withRSA", "broken"),
        ("Mac", "HMAC-SHA1", "accepted"), ("Cipher", "AESWrap", "accepted"), ("Cipher", "PBEWITHSHAAND3-KEYTRIPLEDES-CBC", "broken"),
        ("Cipher", "DES/CBC/PKCS5Padding", "broken"), ("Cipher", "TripleDES/CBC/NoPadding", "broken"),
        ("Cipher", "Blowfish/CTR/NoPadding", "broken"), ("Cipher", "AES/ECB/PKCS7Padding", "broken"),
        ("Cipher", "Rijndael/ECB/NoPadding", "broken"), ("Cipher", "AES_256/GCM/NoPadding", "accepted"),
        ("Cipher", "AES/CBC/PKCS5Padding", "accepted"), ("Cipher", "RSA/ECB/OAEPWithSHA-256AndMGF1Padding", "accepted"),
        ("Cipher", "RSA/NONE/OAEPPadding", "accepted"), ("Cipher", "RSA/ECB/PKCS1Padding", "broken"),
        ("Cipher", "RSA/ECB/OAEPWithSHA-1AndMGF1Padding", "accepted"), ("Cipher", "AES/ECB/NoPadding", "broken"))],
    ("a-verdict-records-the-canonical-key-it-was-screened-by", "Cipher", "AES_256/ECB/NoPadding", "P", None,
     {"status": "broken", "canonical": "AES/ECB/NoPadding", "keySize": 256}),
    ("a-component-verdict-cites-its-rule", "Cipher", "ARCFOUR/ECB/NoPadding", "P", None, {"status": "broken", "cites_in": "rfc7465"}),
    *[(f"target-sdk-{sdk}", "MessageDigest", "SHA-256", "BC", sdk, {"status": s})
      for sdk, s in ((None, "accepted"), (27, "accepted"), (28, "platform_deprecated"), (36, "platform_deprecated"))],
    ("platform-rows-are-per-provider", "MessageDigest", "SHA-256", "AndroidOpenSSL", 36, {"status": "accepted"}),
    ("a-name-off-the-platform-list-stays-accepted", "KeyPairGenerator", "RSA", "BC", 36, {"status": "accepted"}),
    ("a-name-on-the-platform-list-is-gated", "KeyPairGenerator", "EC", "BC", 36, {"status": "platform_deprecated"}),
    ("broken-outranks-platform-deprecated", "MessageDigest", "MD5", "BC", 36, {"status": "broken"}),
    ("a-platform-row-without-a-crypto-row-is-unknown-until-gated", "KeyFactory", "RSA", "BC", None, {"status": "unknown"}),
    ("a-platform-row-without-a-crypto-row-gated", "KeyFactory", "RSA", "BC", 28, {"status": "platform_deprecated"}),
    *[(f"by-its-source-{n}", t, n, "P", None, cited(s, c)) for t, n, s, c in (
        ("Cipher", "PBEWITHSHA256AND128BITAES-CBC-BC", "broken", "rfc7292"), ("Cipher", "PBEWITHSHA1AND256BITAES-CBC-BC", "broken", "rfc7292"),
        ("Cipher", "PBEWITHSHAANDTWOFISH-CBC", "broken", "rfc7292"), ("Cipher", "PBEWITHMD5AND192BITAES-CBC-OPENSSL", "broken", "rfc8018"),
        ("Cipher", "DESedeWrap/CBC/NoPadding", "broken", "800-131Ar2.pdf"), ("Signature", "NONEWITHDSA", "broken", "186-5.pdf"),
        ("Signature", "ML-DSA-65", "accepted", "FIPS.204.pdf"), ("KeyPairGenerator", "ML-KEM-768", "accepted", "FIPS.203.pdf"))],
    *[(f"unlisted-{t}-{n}", t, n, "P", None, UNLISTED) for t, n in (
        ("Cipher", "PBEWithHmacSHA256AndAES_256"), ("MessageDigest", "SHAKE128-256"), ("KeyStore", "PKCS12"),
        ("Cipher", "AES/GCM-SIV/NoPadding"), ("Cipher", "AES_256/GCM-SIV/NoPadding"), ("Signature", "NONEwithRSA"),
        ("Signature", "NONEwithECDSA"), ("Signature", "HSS/LMS"), ("Mac", "PBEWithHmacSHA1"), ("Mac", "HmacPBESHA256"))],
]


def fields(verdict, wanted):
    got = {k: getattr(verdict, k) for k in wanted if k not in ("cites", "cites_in")}
    if "cites" in wanted:
        got["cites"] = wanted["cites"] if verdict.source.endswith(wanted["cites"]) else verdict.source
    if "cites_in" in wanted:
        got["cites_in"] = wanted["cites_in"] if wanted["cites_in"] in verdict.source else verdict.source
    return got


@pytest.mark.parametrize("engine_type, name, provider, target_sdk, want", [pytest.param(*row[1:], id=row[0]) for row in VERDICTS])
def test_verdict(engine_type, name, provider, target_sdk, want):
    verdict = HANDLER.for_app(HANDLER.verdict(engine_type, name), engine_type, provider, target_sdk)
    assert fields(verdict, want) == want


BUILT = {"items": "a" * 64, "profiles": "b" * 64}
ITEMS = [Item(1, "MessageDigest", "MD5", "P", "f"), Item(2, "MessageDigest", "SHA-256", "P", "f")]
GOOD = {1: Verdict("broken", "r", "s", "MD5"), 2: Verdict("accepted", "r", "s", "SHA-256")}
MODEL = {1: Verdict("broken", "withdrawn", "model:" + "f" * 12, "MD5"), 2: Verdict("accepted", "r", "s", "SHA-256")}
CONFLICT = ScreeningHandler(HANDLER.screening, replace(NAMES, conflicts={("MessageDigest", "FOO5"): "P says MD5, Q says MD4"})).verdict(
    "MessageDigest", "foo5")


# id, the validator's problems, what they are (n: how many; firsts: each problem's text before its first colon; starts: the first's start)
VALIDATORS = [
    ("good-verdicts-have-none", lambda: validate_screen_document(screen_document(GOOD, CATALOG, BUILT), ITEMS, BUILT), {"n": 0}),
    ("one-verdict-per-item-from-the-status-set",
     lambda: validate_screen({1: Verdict("weak", "r", "s"), 3: Verdict("broken", "r", None, "MD5")}, ITEMS), {"firsts": ["1", "2", "3", "3"]}),
    ("a-verdict-without-its-canonical-key", lambda: validate_screen({1: replace(HANDLER.verdict("Cipher", "AES_256/ECB/NoPadding"), canonical=None)},
                                                                    ITEMS[:1]), {"n": 1}),
    ("another-schema-version", lambda: validate_screen_document({**screen_document(GOOD, CATALOG, BUILT), "schemaVersion": 1}, ITEMS, BUILT),
     {"starts": "screen.json does not parse"}),
    ("a-model-sourced-verdict-unreviewed", lambda: validate_screen_document(screen_document(MODEL, CATALOG, BUILT), ITEMS, BUILT), {"n": 1}),
    ("a-model-sourced-verdict-reviewed-by-another", lambda: validate_screen_document(screen_document(MODEL, CATALOG, BUILT, "e" * 12), ITEMS, BUILT),
     {"n": 1}),
    ("a-model-sourced-verdict-reviewed", lambda: validate_screen_document(screen_document(MODEL, CATALOG, BUILT, "f" * 12), ITEMS, BUILT), {"n": 0}),
    ("verdicts-built-from-other-items", lambda: validate_screen_document(screen_document(GOOD, CATALOG, BUILT), ITEMS, {**BUILT, "items": "c" * 64}),
     {"n": 1}),
    ("verdicts-built-from-other-profiles", lambda: validate_screen_document(screen_document(GOOD, CATALOG, BUILT), ITEMS, {**BUILT, "profiles": None}),
     {"n": 1}),
    ("a-name-conflict-is-unknown-with-its-code", lambda: _verdict_problems(1, CONFLICT, None), {"n": 0}),
    ("a-name-conflict-without-its-code", lambda: _verdict_problems(1, replace(CONFLICT, reason="no screening row"), None), {"n": 1}),
]


@pytest.mark.parametrize("problems, want", [pytest.param(*row[1:], id=row[0]) for row in VALIDATORS])
def test_validator(problems, want):
    found = problems()
    got = {"n": len(found), "firsts": sorted(p.split(":")[0] for p in found), "starts": found[0][:len(want.get("starts", ""))] if found else None}
    assert {k: got[k] for k in want} == want, found


def test_a_name_conflict_verdict_names_its_code():
    assert (CONFLICT.status, CONFLICT.reason.split(":")[0]) == ("unknown", "name_conflict")


def test_build_writes_an_accepted_verdict_per_item_beside_items_json(run):
    from cryptobench.shared.paths import GroupingTree
    tree = GroupingTree(run)
    verdicts = read_screen(json.loads(tree.screen.read_text()))
    assert set(verdicts) == {i.id for i in read_items(json.loads(tree.items.read_text()))}
    assert {v.status for v in verdicts.values()} == {"accepted"}


A, B = Verdict("accepted", "r", "S", "SHA-256"), Verdict("broken", "r", "S", "MD5")
PLATFORM = replace(A, status="platform_deprecated")


@pytest.mark.parametrize("current, target, lowers", [
    (A, A, False), (A, B, True), (B, B, True), (B, replace(B, keySize=128), True), (None, B, True), (B, None, False),
    (A, PLATFORM, True), (PLATFORM, PLATFORM, False), (PLATFORM, A, False)])
def test_a_screened_out_target_never_lowers_the_status(current, target, lowers):
    assert refused_target(current, target) is lowers


def test_for_app_raises_a_recorded_verdict_only_at_the_gate():
    recorded = HANDLER.verdict("MessageDigest", "SHA-256")
    assert HANDLER.for_app(recorded, "MessageDigest", "BC", 27) == recorded
    assert HANDLER.for_app(recorded, "MessageDigest", "BC", 28).status == "platform_deprecated"
    broken = HANDLER.verdict("MessageDigest", "MD5")
    assert HANDLER.for_app(broken, "MessageDigest", "BC", 36) == broken
