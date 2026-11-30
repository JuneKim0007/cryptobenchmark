import copy
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from cryptobench.shared.catalogue.algorithms import DIRECTORY, AlgorithmsError, Entry, algorithms, entry_problems, load
from cryptobench.shared.catalogue.glossary import directions_of
from cryptobench.shared.catalogue.recipes import recipes
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.names import fold
from cryptobench.shared.catalogue.views import view_for
from perfrepair.catalog.screening import SCREENING
from perfrepair.catalog.types import types

FIXTURE = Path(__file__).parent / "fixtures" / "types" / "device-items.json"
MD5 = "MessageDigest|MD5"


def _family_types() -> dict[str, str]:
    return {f.id: f.type for f in Families.load().all}


def _copy(tmp_path, file: str, mutate) -> Path:
    target = tmp_path / "algorithms"
    shutil.copytree(DIRECTORY, target)
    path = target / file
    doc = yaml.safe_load(path.read_text())
    mutate(doc)
    path.write_text(yaml.safe_dump(doc))
    return target


def _md5(change):
    return lambda d: change(d["algorithms"][MD5])


def _fact(name: str, **values):
    return _md5(lambda e: next(f for f in e["sourcedOnly"] if f["fact"] == name).update(values))


def _names(change):
    return lambda d: change(d["spellings"], d["sized"])


def _stray(target):
    (target / "digest.none_catalogue.yaml").rename(target / "digest.other_catalogue.yaml")


def _boolean(field, value):
    return lambda d: d["algorithms"]["Cipher|AES/GCM/NoPadding"]["contract"]["input"].__setitem__(field, value)


ECDSA = "Signature|SHA256withECDSA"
SHAKE = "Signature|SHAKE128WITHRSAPSS"

def refusal_id(row):
    """A row's id: its file, then the refusal it expects in words."""
    return f"{(row[0] or 'folder').removesuffix('.yaml')}-{re.sub(r'[^a-z0-9]+', '-', row[2].lower()).strip('-')[:60]}"


# file, its change (a None file: the change takes the copied folder), the refusal's pattern
REFUSED = [

    ("digest.none_catalogue.yaml", _md5(lambda e: e["conditions"]["output"].update(kind="hash")), "output kind"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["required"].append({"name": "iv", "rule": "sometimes", "source": "inferred"})), "nonce rule"),
    ("digest.none_catalogue.yaml", _fact("strengthBits", source="NOWHERE"), "source 'NOWHERE'"),
    ("digest.none_catalogue.yaml", _fact("strengthBits", source="unsourced"), "source 'unsourced'"),
    ("digest.none_catalogue.yaml", _fact("strengthBits", source="sourced", url=None), "no url"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["conditions"]["deterministic"].update(value=True)), "deterministic"),
    ("digest.none_catalogue.yaml", _fact("minSdk", value=0), "minSdk"),
    ("digest.none_catalogue.yaml", _fact("minSdk", value=True), "minSdk"),
    ("digest.none_catalogue.yaml", _fact("minSdk", source="unsourced"), "source 'unsourced'"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e.update(colour="red")), "unknown \\['colour'\\]"),
    # spellings live only in name-index.yaml
    ("digest.none_catalogue.yaml", _md5(lambda e: e.update(aliases=["MD-5"])), "unknown \\['aliases'\\]"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e.pop("providers")), "missing \\['providers'\\]"),
    ("digest.none_catalogue.yaml", _fact("strengthBits", value={"key": "rot13"}), "keyStrength map"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["sourcedOnly"].pop()), "type facts missing"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e.update(contract={"output": {}})), "contract"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["contract"].pop("key")), "is not \\{key, input, output\\}"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["contract"].update(key="keystore")), "contract key 'keystore'"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["contract"]["output"].update(function={"value": "MD5", "assumed": False})),
     "contract output is not a mapping"),
    ("digest.none_catalogue.yaml", _md5(lambda e: e["key"].update(source="hearsay")), "hearsay"),
    ("digest.none_catalogue.yaml", lambda d: d["algorithms"].update({"MD4": d["algorithms"][MD5]}), "is not <type>"),
    ("digest.none_catalogue.yaml", lambda d: d.update(family="mac.secret"), "family"),
    ("common.yaml", lambda d: d.update(deterministicRelied=["noise"]), "deterministicRelied"),
    ("signature.pair_catalogue.yaml", lambda d: d["algorithms"][ECDSA]["key"].update(type="ECDSA"),
     f"{re.escape(ECDSA)}: key.type ECDSA is not a keyTypes name, the names file gives EC"),
    ("signature.pair_catalogue.yaml", lambda d: d["algorithms"][ECDSA]["providers"].update({"BC @ jdk-25": {"key.type": "Ecc"}}),
     f"{re.escape(ECDSA)}: key.type Ecc is not a keyTypes name"),
    *(("signature.pair_catalogue.yaml", lambda d, digest=digest: d["algorithms"][SHAKE]["contract"]["output"].update(digest={"value": digest}),
       rf"Signature\|SHAKE128WITHRSAPSS: {code}") for digest, code in [
        ("SHAKE128", "contract digest SHAKE128 is not canonical, the names file gives SHAKE128-256"),
        ("BLAKE2B", "contract digest BLAKE2B is not canonical, no MessageDigest"),
        (None, "contract digest None is not canonical, no MessageDigest")]),
    ("mac.secret_catalogue.yaml", lambda d: d["algorithms"]["Mac|HmacSHA256"]["key"].update(type="HmacSHA256"),
     r"Mac\|HmacSHA256: key.type HmacSHA256 is not a keyTypes name, the names file gives HMAC"),
    ("name-index.yaml", _names(lambda n, s: s["Cipher"]["AES_128"].update(keySize=136)), "Cipher AES_128: sized Cipher\\|AES keySize 136 is no entry that accepts it"),
    ("name-index.yaml", _names(lambda n, s: s["KeyGenerator"].update({"AES-GMAC_8": {"name": "AES-GMAC", "keySize": 8}})),
    "sized KeyGenerator\\|AES-GMAC keySize 8"),
    ("name-index.yaml", _names(lambda n, s: n["MessageDigest"].update({"md5": n["MessageDigest"].pop("MD5")})), "MessageDigest\\|MD5: id not canonical"),
    (None, _stray, "digest.other_catalogue.yaml: not a family.*no digest.none_catalogue.yaml"),
    ("common.yaml", lambda d: d.update(schemaVersion=0), "^unsupported_schema_version: common.yaml: 0, this build reads 1$"),
    *(("cipher.secret_catalogue.yaml", _boolean(field, value), "is not a boolean") for field in ("passwordBased", "wrap", "prehashed") for value in (1, 0, "TRUE")),
]


@pytest.mark.parametrize("file, mutate, code", [pytest.param(*row, id=refusal_id(row)) for row in REFUSED])
def test_refused(tmp_path, file, mutate, code):
    if file is None:
        target = _copy(tmp_path, "common.yaml", lambda d: None)
        mutate(target)
    else:
        target = _copy(tmp_path, file, mutate)
    with pytest.raises(AlgorithmsError, match=code):
        load(target)


def _leaves(raw):
    yield from [raw["key"], *raw["required"], *raw["optional"], *raw["conditions"].values(), *raw["sourcedOnly"]]


def raw(family, ident):
    return algorithms().of(family, ident).raw


def over(family, ident, build):
    return raw(family, ident)["providers"][build]


CONSCRYPT = "BundledConscrypt @ org.conscrypt:conscrypt-android:2.5.3"
BUNDLED_BC = "BundledBC @ org.bouncycastle:bcprov-jdk18on:1.79"


def unscreened_names():
    by_type = {}
    for (family, name) in types().rows:
        by_type.setdefault(_family_types()[family], set()).add(name)
    crypto = yaml.safe_load(SCREENING.read_text())["crypto"]
    return [(engine, n) for engine, names in crypto.items() if engine in by_type for n in names if fold(n) not in by_type[engine]]


def unlisted_urls():
    catalogue = algorithms()
    listed = set(catalogue.common.sources.values())
    return [e.id for e in catalogue.entries for leaf in _leaves(e.raw) if leaf["source"] == "sourced" and leaf["url"] not in listed] + \
        [e.id for e in catalogue.entries if [s for s in e.raw["sourcedOnly"] if s["value"] is None and s["source"] == "sourced"]]


def reviewed(identifier, facts):
    family = next(e.family for e in algorithms().entries if e.id == identifier)
    found = raw(family, identifier)
    return {"required": lambda: found["required"], "authenticated": lambda: found["conditions"]["authenticated"],
            "key": lambda: found["key"]["bytes"]}[facts]()


ABSENT = object()


def value_at(entry: dict, path: str):
    """The value at an override path: required.<name> or optional.<name> is the row of that name, ABSENT when none holds it."""
    steps = path.split(".")
    node = entry
    if steps[0] in ("required", "optional"):
        node = next((r for r in entry.get(steps[0]) or [] if r.get("name") == steps[1]), None)
        steps = steps[2:]
        if node is None:
            return None if not steps else ABSENT
    for step in steps:
        if not isinstance(node, dict) or step not in node:
            return ABSENT
        node = node[step]
    return node


def unexplained_differences():
    differing = set()
    for e in algorithms().entries:
        base = {k: v for k, v in e.raw.items() if k != "providers"}
        for build, overrides in e.raw["providers"].items():
            for path in overrides:
                if value_at(base, path) not in (ABSENT, None):
                    keystore = build.startswith("AndroidKeyStore") and path in ("key.origin", "contract.key")
                    standard = path == "conditions.deterministic" and e.raw["conditions"]["deterministic"]["source"] == "sourced"
                    password_alias = e.canonical.startswith("PBEWithHmac") and ("AndroidOpenSSL" in build or "BundledConscrypt" in build)
                    oaep_alias = e.canonical == "RSA/ECB/OAEPWithSHA-224AndMGF1Padding" and build.startswith("AndroidKeyStore") and path == "optional.digest"
                    reset = path.startswith("lifecycle.reset.") and overrides[path]["source"] == "measured"
                    made_key = path == "key.type" and e.raw["key"]["source"] == "measured"
                    if not (keystore or standard or password_alias or oaep_alias or reset or made_key):
                        differing.add((e.id, build, path))
    return differing


def oaep_224_digest():
    identifier = "Cipher|RSA/ECB/OAEPWithSHA-224AndMGF1Padding"
    rows = {a: next(r for r in view_for(identifier, f"AndroidKeyStoreBCWorkaround @ android-{a}")["optional"] if r["name"] == "digest")
            for a in (26, 30, 33, 36)}
    return {a: (r["default"], r["source"]) for a, r in rows.items()}


def password_iv_recipes():
    entries = [e for e in algorithms().entries if e.required("salt") and e.required("iv")]
    return (bool(entries), {e.id: {e.required(n)["recipe"] for n in ("salt", "iterationCount", "iv")} for e in entries if
                            {e.required(n)["recipe"] for n in ("salt", "iterationCount", "iv")} != {"jca.pbeIvSpec"}},
            recipes().roles("jca.pbeIvSpec"), types().of("cipher.secret", "PBEWithHmacSHA256AndAES_256").properties.parameters)


def entry_problems_after(ident, change):
    catalogue = algorithms()
    changed = copy.deepcopy(catalogue.of("cipher.secret", ident).raw)
    change(changed)
    return entry_problems(Entry(ident, "cipher.secret", changed), catalogue.common, None, recipes())


def set_row(name, **values):
    return lambda r: next(row for row in r["required"] if row["name"] == name).update(values)


NO_RESET_CIPHERS = ("Cipher|AES/GCM/NoPadding", "Cipher|ARIA/GCM/NoPadding", "Cipher|ChaCha20-Poly1305")


def gmac_resets():
    none = {e.id for e in algorithms().family("mac.secret") if e.raw["lifecycle"]["reset"]["forward"]["value"] == "none"}
    return (bool(none), all(i.endswith("-GMAC") for i in none), any("DSTU7624" in i for i in none))


def siv_refusing():
    siv = raw("cipher.secret", "Cipher|AES/GCM-SIV/NoPadding")["providers"]
    return {b for b, o in siv.items() if o.get("lifecycle.reset.forward", {}).get("value") == "none"}


def reset_directions():
    return [e.id for e in algorithms().entries if set(e.raw["lifecycle"]["reset"]) != directions_of(e.raw["operations"]["value"])]


def cited_standards():
    return sorted(e.id for e in algorithms().family("signature.pair") if e.raw["conditions"]["deterministic"]["source"] == "sourced")


def deterministic_of(ident):
    found = raw("signature.pair", ident)["conditions"]["deterministic"]
    return (found["source"], found["value"])


MEASURED_RESET = {"forward": {"value": "none", "source": "measured"}, "reverse": {"value": "afterInit", "source": "measured"}}

# id, the read over the packaged catalogues, its value
FACTS = [
    ("every-family-has-a-catalogue", lambda: {e.family for e in algorithms().entries} == set(_family_types()), True),
    ("every-entry-its-family-s-engine-type", lambda: [e.id for e in algorithms().entries if e.type != _family_types()[e.family]], []),
    ("every-screening-name-of-a-family-engine-has-a-type", unscreened_names, []),
    ("every-device-item-with-a-canonical-name-has-a-type",
     lambda: [i for i in json.loads(FIXTURE.read_text())["items"] if types().of(i["family"], i["canonical"]) is None], []),
    ("device-items-floor", lambda: len(json.loads(FIXTURE.read_text())["items"]) > 0, True),
    ("a-type-fact-builds-disagree-on-is-undecided",
     lambda: sorted((e.type, e.canonical) for e in algorithms().entries if "deterministic" not in e.raw["conditions"]),
     [("Cipher", "PBEWithSHA1AndRC4_128"), ("Cipher", "PBEWithSHA1AndRC4_40"), ("Cipher", "RSA")]),
    ("rsa-sunjce-never-deterministic", lambda: over("cipher.pair", "Cipher|RSA", "SunJCE @ jdk-25")["conditions.deterministic"]["value"], "never"),
    ("rsa-bc-always-deterministic", lambda: over("cipher.pair", "Cipher|RSA", "BC @ jdk-25")["conditions.deterministic"]["value"], "always"),
    ("rsa-type-not-deterministic", lambda: types().of("cipher.pair", "RSA").properties.deterministic, False),
    *((f"strength-{name}-{key}", lambda family=family, name=name, key=key: types().strength(types().of(family, name), key), bits)
      for family, name, key, bits in [
        ("digest.none", "SHA-256", None, 128), ("digest.none", "MD5", None, 0), ("cipher.secret", "AES/CBC/PKCS5Padding", 256, 256),
        ("cipher.secret", "AES/CBC/PKCS5Padding", None, None), ("signature.pair", "SHA256withRSA", 2048, 112),
        ("signature.pair", "SHA256withRSA", 4096, 128), ("signature.pair", "SHA1withRSA", 3072, 80),
        ("cipher.pair", "RSA/ECB/OAEPPadding", 512, 0), ("signature.pair", "ML-DSA", 1, None)]),
    ("names-fold", lambda: types().of("digest.none", "sha-256") is types().of("digest.none", "SHA-256"), True),
    ("unknown-names-have-no-type", lambda: (types().of("digest.none", "NOPE"), types().of("digest.none", None), types().of("mac.secret", "SHA-256")),
     (None, None, None)),
    ("an-entry-states-its-contract", lambda: bool(algorithms().of("cipher.secret", "Cipher|PBEWithHmacSHA1AndAES_128").contract), True),
    ("pbe-hmac-type-parameters-pbe", lambda: types().of("cipher.secret", "PBEWithHmacSHA1AndAES_128").properties.parameters, "pbe"),
    ("every-entry-sources-its-strength", lambda: [e.id for e in algorithms().entries if e.sourced("strengthBits") is None], []),
    ("every-cited-url-listed-and-no-null-fact-sourced", unlisted_urls, []),
    ("reviewed-keygen-aes-requires-nothing", lambda: reviewed("KeyGenerator|AES", "required"), []),
    ("reviewed-elgamal-requires-nothing", lambda: reviewed("KeyPairGenerator|ELGAMAL", "required"), []),
    *((f"reviewed-{ident}-authenticated", lambda ident=ident: reviewed(ident, "authenticated"), {"value": True, "source": "measured"})
      for ident in ("Cipher|ECIES", "Cipher|SM2", "Signature|NONEwithECDSAinP1363Format")),
    ("reviewed-gcm-siv-key-bytes", lambda: reviewed("Cipher|AES/GCM-SIV/NoPadding", "key"), [16, 32]),
    ("pkcs1-input-limited-by-key-size", lambda: raw("cipher.pair", "Cipher|RSA/ECB/PKCS1Padding")["conditions"]["input"],
     {"value": "maxBytes", "bytes": 245, "source": "measured"}),
    ("ml-dsa-65-base-is-the-standard-s-default",
     lambda: (lambda d: (d["source"], "FIPS.204" in d["url"], d["value"]))(raw("signature.pair", "Signature|ML-DSA-65")["conditions"]["deterministic"]),
     ("sourced", True, "never")),
    ("ml-dsa-65-bundled-bc-differs", lambda: over("signature.pair", "Signature|ML-DSA-65", BUNDLED_BC)["conditions.deterministic"],
     {"value": "always", "source": "measured"}),
    ("gcm-no-base-reuse-refused", lambda: "reuseRefused" in raw("cipher.secret", "Cipher|AES/GCM/NoPadding")["conditions"], False),
    ("gcm-sunjce-refuses-reuse", lambda: over("cipher.secret", "Cipher|AES/GCM/NoPadding", "SunJCE @ jdk-25")["conditions.reuseRefused"]["value"], True),
    ("gcm-bundled-bc-allows-reuse", lambda: over("cipher.secret", "Cipher|AES/GCM/NoPadding", BUNDLED_BC)["conditions.reuseRefused"]["value"], False),
    ("gcm-no-base-key-bytes", lambda: "bytes" in raw("cipher.secret", "Cipher|AES/GCM/NoPadding")["key"], False),
    ("gcm-conscrypt-key-bytes", lambda: over("cipher.secret", "Cipher|AES/GCM/NoPadding", CONSCRYPT)["key.bytes"], [16, 32]),
    ("gcm-bc-key-bytes", lambda: over("cipher.secret", "Cipher|AES/GCM/NoPadding", "BC @ jdk-25")["key.bytes"], [16, 24, 32]),
    ("a-base-and-a-build-differ-only-by-a-kept-fix", unexplained_differences, set()),
    ("pbe-md5-des-parameters-pbe", lambda: types().of("cipher.secret", "PBEWithMD5AndDES").properties.parameters, "pbe"),
    ("chacha-iv-unique", lambda: (lambda c: (c.parameters, c.nonceRequired))(types().of("cipher.secret", "ChaCha20").properties), ("iv", "unique")),
    ("oaep-224-digest-measured-only-where-it-ran", oaep_224_digest,
     {26: ("SHA-256", "inferred"), 30: ("SHA-256", "inferred"), 33: ("SHA-256", "measured"), 36: ("SHA-256", "measured")}),
    ("conscrypt-password-refusal-measured-on-the-alias",
     lambda: (lambda o: (o["required.password"], o["required.secretKey"]["source"]))(over("cipher.secret", "Cipher|PBEWithHmacSHA256AndAES_128", CONSCRYPT)),
     (None, "measured")),
    ("gcm-keystore-born-keys-by-build",
     lambda: [over("cipher.secret", "Cipher|AES/GCM/NoPadding", f"AndroidKeyStoreBCWorkaround @ android-{a}")["contract.key"] for a in (26, 30, 33, 36)],
     ["provider"] * 4),
    # an app key "works" on 33 only because the provider hands it to a software cipher; the key it can use itself stays inside
    ("oaep-256-keystore-born-keys-by-build",
     lambda: [over("cipher.pair", "Cipher|RSA/ECB/OAEPWithSHA-256AndMGF1Padding", f"AndroidKeyStoreBCWorkaround @ android-{a}")["key.origin"] for a in (26, 33)],
     ["provider", "provider"]),
    ("a-password-cipher-with-an-iv-takes-one-object", password_iv_recipes, (True, {}, {"salt", "iterationCount", "iv"}, "pbe")),
    ("a-build-s-own-iv-stays-its-own-object",
     lambda: over("cipher.secret", "Cipher|PBEWithHmacSHA256AndAES_128", CONSCRYPT)["required.iv"]["recipe"], "jca.ivSpec"),
    ("two-objects-for-one-call-are-refused",
     lambda: any("init takes one object" in p for p in entry_problems_after("Cipher|PBEWithHmacSHA256AndAES_256", set_row("iv", recipe="jca.ivSpec"))), True),
    ("rc4-derived-key-passed-to-generate-secret",
     lambda: {r["passedTo"] for r in raw("cipher.secret", "Cipher|PBEWithSHA1AndRC4_128")["required"] if r.get("recipe") == "jca.pbeKeySpecDerived"},
     {"generateSecret"}),
    ("one-object-split-across-two-calls-is-refused",
     lambda: "recipe jca.pbeKeySpecDerived is one object, the rows pass it to ['generateSecret', 'init']" in
     entry_problems_after("Cipher|PBEWithSHA1AndRC4_128", set_row("salt", passedTo="init")), True),
    *((f"nonce-aead-reset-{ident}", lambda ident=ident: raw("cipher.secret", ident)["lifecycle"]["reset"], MEASURED_RESET) for ident in NO_RESET_CIPHERS),
    ("only-the-gmacs-a-run-refused-lose-their-reset", gmac_resets, (True, True, False)),
    *((f"reset-after-init-{ident}", lambda ident=ident: raw("cipher.secret", ident)["lifecycle"]["reset"]["forward"]["value"], "afterInit")
      for ident in ("Cipher|AES/CCM/NoPadding", "Cipher|AES/GCM-SIV/NoPadding", "Cipher|ARIA/CCM/NoPadding")),
    ("gcm-siv-conscrypt-refuses-a-second-encrypt", siv_refusing,
     {"AndroidOpenSSL @ android-30", "AndroidOpenSSL @ android-33", "AndroidOpenSSL @ android-36", CONSCRYPT}),
    ("reset-holds-the-directions-of-the-operations", reset_directions, []),
    ("a-digest-reset-is-measured-forward",
     lambda: (lambda d: (set(d), d["forward"]["source"]))(raw("digest.none", "MessageDigest|SHA-256")["lifecycle"]["reset"]), ({"forward"}, "measured")),
    ("hss-lms-resets-reverse", lambda: set(raw("signature.pair", "Signature|HSS/LMS")["lifecycle"]["reset"]), {"reverse"}),
    ("rc5-provider-spec-inferred", lambda: algorithms().of("cipher.secret", "Cipher|RC5-64").required("providerSpec")["source"], "inferred"),
    ("kem-public-key-inferred",
     lambda: (lambda kem: (len(kem), {e.required("publicKey")["source"] for e in kem}))([e for e in algorithms().family("keygen.none") if e.required("publicKey")]),
     (5, {"inferred"})),
    ("a-standard-is-cited-only-for-its-own-names", cited_standards,
     ["Signature|ML-DSA", "Signature|ML-DSA-44", "Signature|ML-DSA-65", "Signature|ML-DSA-87", "Signature|SLH-DSA-SHA2-128S"]),
    *((f"measured-not-cited-{ident}", lambda ident=ident: deterministic_of(ident), ("measured", "always"))
      for ident in ("Signature|MLDSA44-Ed25519-SHA512", "Signature|SPHINCSPLUS", "Signature|HASH-ML-DSA")),
]


@pytest.mark.parametrize("read, value", [pytest.param(*row[1:], id=row[0]) for row in FACTS])
def test_fact(read, value):
    assert read() == value
