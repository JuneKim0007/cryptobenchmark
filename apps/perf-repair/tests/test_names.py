"""The name index: tests/contracts/catalogue/name-index-cases.yaml (Kotlin's AlgorithmNamesTest reads it too) resolves spellings, key types
and refusals alike; every catalogued spelling resolves to its name; a probe's aliases add names; key formats fold."""
import pytest
import yaml

from cryptobench.shared import paths
from cryptobench.shared.catalogue.names import CATALOG, Canonical, Names, NamesError
from perfrepair.data_handler.inbound.probe import Probe

CASES = yaml.safe_load((paths.repo().contract_catalogue / "name-index-cases.yaml").read_text())


@pytest.fixture(scope="module")
def names():
    return Names.load()


def refused_by(body):
    def load(_names, t):
        (t / "names.yaml").write_text("schemaVersion: 2\n" + body)
        return Names.load(t / "names.yaml")
    return load


def every_spelling(names, _t):
    doc = yaml.safe_load(CATALOG.read_text())
    return [(engine_type, spelling) for engine_type, spellings in doc["spellings"].items() for canonical, aliases in spellings.items()
            for spelling in [canonical, *aliases, canonical.lower()] if names.canonical(engine_type, spelling) != Canonical(canonical)]


def probed(*services):
    return Probe({"providers": [{"name": p, "services": [{"type": t, "algorithm": a, "aliases": al}]} for p, t, a, al in services]})


# id, the read on (names, tmp folder), its value, or (NamesError, its code, words it holds)
ROWS = [
    *((f"case-{c['type']}:{c['name']}", lambda n, _t, c=c: n.canonical(c["type"], c["name"]), Canonical(c["canonical"], c["keySize"], c["known"]))
      for c in CASES["cases"]),
    *((f"key-type-{c['name']}", lambda n, _t, c=c: n.key_type(c["name"]), Canonical(c["canonical"], c["keySize"], c["known"])) for c in CASES["keyTypes"]),
    *((f"refused-{c['id']}", refused_by(c["body"]), (NamesError, c["code"], c["says"])) for c in CASES["refusals"]),
    ("every-catalogued-spelling", every_spelling, []),
    # Kotlin reads any spellings: that is not a mapping as no section
    ("refused-spellings-a-list", refused_by("spellings: [SHA-1]\n"), (NamesError, "names_schema", "spellings: is not a mapping")),
    ("refused-spellings-a-word", refused_by("spellings: SHA-1\n"), (NamesError, "names_schema", "spellings: is not a mapping")),
    ("probe-alias-unknown-to-the-catalog", lambda n, _t: n.canonical("Cipher", "vendorgcm"), Canonical("vendorgcm", None, False)),
    ("probe-alias-adds-a-name", lambda n, _t: probed(("P", "Cipher", "AES/GCM/NoPadding", ["VENDORGCM"])).names(n).canonical("Cipher", "vendorgcm"),
     Canonical("AES/GCM/NoPadding")),
    ("key-format-folds", lambda n, _t: n.key_format("pkcs#8"), Canonical("PKCS#8")),
    ("key-format-unknown", lambda n, _t: n.key_format("PEM").known, False),
]


@pytest.mark.parametrize("read, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_names(names, tmp_path, read, expected):
    if isinstance(expected, tuple) and expected[:1] == (NamesError,):
        with pytest.raises(NamesError) as refused:
            read(names, tmp_path)
        assert (refused.value.code, expected[2] is None or expected[2] in str(refused.value)) == (expected[1], True)
        if expected[1] == "names_schema":
            assert str(refused.value) == f"names_schema: {tmp_path / 'names.yaml'}: {expected[2]}"
    else:
        assert read(names, tmp_path) == expected
