
import pytest
import yaml

from cryptobench.shared.catalogue.names import Names
from perfrepair.catalog.screening import SCREENING, Screening, ScreeningError
from testkit.compare import Matches
from testkit.files import yaml_file

NAMES = Names.load()
SOURCES = {"S": "https://example.org/s"}


def load(tmp_path, **sections):
    doc = {"schemaVersion": 1, "sources": SOURCES, **sections}
    return Screening.load(yaml_file(tmp_path / "s.yaml", doc), NAMES)


def row(status="deprecated", source="S"):
    return {"status": status, "reason": "r", "source": source}


def test_the_shipped_screening_loads_with_every_key_canonical():
    screening = Screening.load(SCREENING, NAMES)
    assert screening.crypto[("MessageDigest", "SHA-1")].status == "deprecated"
    assert screening.crypto[("Signature", "SHA256WITHRSA")].status == "accepted"
    assert screening.crypto[("Cipher", "AES/CBC/PKCS5PADDING")].status == "accepted"
    assert screening.crypto[("Mac", "SSLMACMD5")].source.endswith("rfc7568")
    assert [k for k, rule in screening.crypto.items() if rule.source == "unsourced"] == []
    assert screening.platform[("BC", "KeyFactory", "RSA")].removedApi is None


def test_every_shipped_row_holds_only_status_reason_and_source():
    # an unquoted comma in a flow mapping cuts the reason short and makes a stray key
    crypto = yaml.safe_load(SCREENING.read_text())["crypto"]
    assert [n for rows in crypto.values() for n, r in rows.items() if set(r) != {"status", "reason", "source"}] == []


def platform(**over):
    return {"provider": "P", "deprecatedApi": 28, "removedApi": 31, "reason": "r", "source": "S",
            "names": {"MessageDigest": ["MD5"]}, **over}


def text(body):
    return lambda tmp_path: Screening.load(yaml_file(tmp_path / "s.yaml", body), NAMES)


def sections(**parts):
    return lambda tmp_path: load(tmp_path, **parts)


# id, the catalog (given tmp_path) -> the refusal's line ({path} for the file)
REFUSED = [
    *((f"a-non-canonical-key-{name}", sections(crypto={"MessageDigest": {name: row()}}), f"screening_key_not_canonical: crypto MessageDigest {name}: {said}")
      for name, said in (("SHA1", "canonical is SHA-1"), ("sha-1", "canonical is SHA-1"), ("NOPE", "not in name-index.yaml"))),
    ("a-sized-spelling-is-not-a-key", sections(crypto={"Cipher": {"AES_128": row()}}), "screening_key_not_canonical: crypto Cipher AES_128: canonical is AES"),
    ("every-problem-is-reported-at-once", sections(crypto={"MessageDigest": {"MD5": row(status="weak"), "SHA-256": row(source="NOWHERE")}}), "screening_status: crypto MessageDigest MD5: 'weak' is not one of ['deprecated', 'accepted']; screening_source: crypto MessageDigest SHA-256: 'NOWHERE' is not in sources"),
    ("another-schema-version", text("schemaVersion: 2\n"), "unsupported_schema_version: s.yaml: 2, this build reads 1"),
    ("unreadable-yaml", text("a: [\n"), "screening_yaml: {path}: expected the node content, but found '<stream end>' at line 2 column 1"),
    ("a-section-of-the-wrong-shape", text("schemaVersion: 1\ncrypto: 3\n"), Matches(r"screening_shape: \{path\}: a section has the wrong shape \(.*\)")),
    ("a-catalog-that-is-not-a-mapping", text("- a\n"), "screening_yaml: {path}: a list, not a mapping"),
    ("a-component-only-deprecates-and-names-catalog-modes",
     sections(components={"Cipher": {"base": {"DES": row(status="accepted")}, "mode": {"XYZ": row()}}}), "screening_component_status: Cipher base DES: a component rule only deprecates; screening_key_not_canonical: components mode Cipher XYZ: not a catalog mode"),
    ("an-accepted-row-a-component-deprecates-is-a-contradiction",
     sections(crypto={"Cipher": {"AES/ECB/NoPadding": row(status="accepted")}}, components={"Cipher": {"mode": {"ECB": row()}}}), "screening_contradiction: crypto Cipher AES/ECB/NOPADDING is accepted but a component deprecates it: r"),
    ("a-platform-rule-needs-ordered-api-levels", sections(platform=[platform(removedApi=20)]), "screening_platform: platform[0] P: deprecatedApi 28, removedApi 20"),
    ("a-name-listed-by-two-platform-rules-is-a-duplicate", sections(platform=[platform(), platform(removedApi=None)]), "screening_duplicate: platform[1] P MessageDigest MD5 is listed twice"),
    ("platform-names-must-be-canonical", sections(platform=[platform(names={"MessageDigest": ["SHA1"]})]), "screening_key_not_canonical: platform[0] P MessageDigest SHA1: canonical is SHA-1"),
]


@pytest.mark.parametrize("catalog, line", [pytest.param(*row_[1:], id=row_[0]) for row_ in REFUSED])
def test_refused(tmp_path, catalog, line):
    with pytest.raises(ScreeningError) as e:
        catalog(tmp_path)
    assert str(e.value).replace(str(tmp_path / "s.yaml"), "{path}") == line
