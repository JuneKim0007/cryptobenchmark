"""Static entry checks: form, family against engine type, one id across the catalogues."""
import copy

import pytest

from cryptobench.shared.catalogue.algorithms import Algorithms, Entry, algorithms, entry_problems
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.names import Names
from perfrepair.validation.catalogue_entry import entry_check

FAMILIES, NAMES = Families.load(), Names.load()
SHA = "MessageDigest|SHA-256"


def catalogue_problems(catalogue: Algorithms) -> list[str]:
    """Every entry's problems, each as `<family> <id>: <problem>`."""
    return [f"{e.family} {e.id}: {p}" for e in catalogue.entries for p in entry_check(e, catalogue, FAMILIES, NAMES)]


def _with(entry: Entry) -> Algorithms:
    catalogue = algorithms()
    return Algorithms((*catalogue.entries, entry), catalogue.common)


def _sha(family="digest.none", identifier=SHA, change=None) -> Entry:
    raw = copy.deepcopy(algorithms().of("digest.none", SHA).raw)
    if change:
        change(raw)
    return Entry(identifier, family, raw)


def _problems(family, identifier, change):
    entry = algorithms().of(family, identifier)
    raw = copy.deepcopy(entry.raw)
    change(raw)
    return entry_problems(Entry(entry.id, entry.family, raw), algorithms().common)


def checked(**options):
    entry = _sha(**options)
    return entry_check(entry, _with(entry), FAMILIES, NAMES)


def said(problems, words):
    return any(words in p for p in problems)


def secret_key_to_update(raw):
    next(r for r in raw["required"] if r["name"] == "secretKey").update(passedTo="update")


def output_bytes(raw):
    raw["conditions"]["output"].update(bytes=8)


# id, the read, its value
ROWS = [
    ("the-packaged-catalogues-pass-every-static-check", lambda: catalogue_problems(algorithms()), []),
    ("a-listed-entry-passes", lambda: entry_check(algorithms().of("digest.none", SHA), algorithms(), FAMILIES, NAMES), []),
    ("a-new-entry-already-held-is-refused", lambda: "id is in 2 catalogues: ['digest.none', 'digest.none']" in checked(), True),
    *((f"id-not-canonical-{name}", lambda name=name, words=words: f"id not canonical, {words}" in checked(identifier=f"MessageDigest|{name}"), True)
      for name, words in [("SHA256", "the names file gives SHA-256 keySize None"), ("2.16.840.1.101.3.4.2.1", "the names file gives SHA-256 keySize None"),
                          ("sha-256", "the names file gives SHA-256 keySize None"), ("SHA-999", "the names file has no MessageDigest SHA-999")]),
    ("a-family-that-does-not-fit-the-engine-type",
     lambda: "engine type MessageDigest does not fit family mac.secret (Mac)" in checked(family="mac.secret", identifier="MessageDigest|SHA-998"), True),
    ("a-malformed-entry-names-its-form-problem",
     lambda: checked(identifier="MessageDigest|SHA-997", change=lambda r: r.pop("lifecycle"))[0].startswith("fields missing ['lifecycle']"), True),
    ("a-generator-states-no-result-length", lambda: said(_problems("keygen.none", "KeyGenerator|AES", output_bytes), "states no result length"), True),
    ("an-agreement-states-no-result-length", lambda: said(_problems("agreement.peer", "KeyAgreement|ECDH", output_bytes), "states no result length"), True),
    ("a-stated-length-is-what-the-formula-fixes", lambda: said(_problems("signature.pair", "Signature|SHA256withECDSA", output_bytes), "is not what formula"), True),
    ("a-row-goes-only-to-a-call-its-role-takes",
     lambda: said(_problems("cipher.secret", "Cipher|AES/CBC/NoPadding", secret_key_to_update), "passedTo 'update' on Cipher"), True),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_entry(read, value):
    assert read() == value
