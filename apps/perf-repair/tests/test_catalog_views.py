"""What a catalogue read returns: an agent's view of one entry holds only its provider build's facts (a provider's behaviour and a shared
deviation reach exactly the entries and builds they name); the group reads hold exactly what groups.yaml and the catalogues hold."""
import json
import shutil

import pytest
import yaml

from cryptobench.shared.catalogue.algorithms import DIRECTORY, Algorithms, AlgorithmsError, Entry, algorithms, load
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.groups import CATALOG as GROUPS
from cryptobench.shared.catalogue.overrides import apply_override
from cryptobench.shared.catalogue.provider_builds import ProviderBuildError, provider_builds
from cryptobench.shared.catalogue.recipes import recipes
from cryptobench.shared.catalogue.views import get_group, list_groups, view_for
from testkit.files import yaml_file

GCM, PBE, PBE256, WRAP = "Cipher|AES/GCM/NoPadding", "Cipher|PBEWithHmacSHA256AndAES_128", "Cipher|PBEWithHmacSHA256AndAES_256", "Cipher|DESedeWrap"
TAG = {"name": "tagBits", "accepted": [96, 104, 112, 120, 128], "default": 128, "source": "measured"}
BC_TAGS = [32, 64, 96, 104, 112, 120, 128]
BC, OPENSSL = "BC @ android-26", "AndroidOpenSSL @ android-33"
KEYSTORE, WORKAROUND = "AndroidKeyStore @ android-26", "AndroidKeyStoreBCWorkaround @ android-{}"
CONSCRYPT = "BundledConscrypt @ org.conscrypt:conscrypt-android:2.5.3"
OTHER = {OPENSSL: {"optional.tagBits.default": 7777}, "SunJCE @ jdk-25": {"conditions.output.bytes": 8888}}
CBC_OUTPUT = {"base": "AES", "mode": "CBC", "padding": "PKCS5Padding"}


def with_providers(t):
    """The real catalogues with a BC tag-length difference, and two other providers' facts, on the GCM entry."""
    target = t / "algorithms"
    if not target.exists():
        shutil.copytree(DIRECTORY, target)
        path = target / "cipher.secret_catalogue.yaml"
        doc = yaml.safe_load(path.read_text())
        doc["algorithms"][GCM]["optional"] = [TAG]
        doc["algorithms"][GCM]["providers"] = {BC: {"optional.tagBits.accepted": BC_TAGS}, **OTHER}
        yaml_file(path, doc)
    return load(target)


def yaml_entry(directory, family, identifier, build=None, catalogue=None):
    """The entry as its yaml holds it, without providers, the build's overrides applied."""
    raw = yaml.safe_load((directory / f"{family}_catalogue.yaml").read_text())["algorithms"][identifier]
    entry = {k: v for k, v in raw.items() if k != "providers"}
    for path, value in ((catalogue or algorithms()).of(family, identifier).raw["providers"].get(build) or {}).items():
        apply_override(entry, path, value)
    return entry


def unleaked(view, keep):
    """The view, after checking it names no other provider's build or value."""
    text = json.dumps(view)
    assert "providers" not in view and not any(p in text for p in [*OTHER, BC] if p != keep) and "7777" not in text and "8888" not in text
    return view


def required_names(identifier, build=None):
    return {r["name"] for r in (view_for(identifier, build) if build else view_for(identifier))["required"]}


def pair_ids():
    return [e.id for e in algorithms().entries if e.family == "cipher.pair"]


def twice():
    catalogue = algorithms()
    entry = catalogue.of("cipher.secret", WRAP)
    return Algorithms((*catalogue.entries, Entry(entry.id, "cipher.pair", entry.raw)), catalogue.common)


class refused(tuple):
    """The error a read raises and a pattern its message matches."""
    def __new__(cls, error, match):
        return super().__new__(cls, (error, match))


# id, the read on a tmp folder, its value (a callable of the tmp folder: computed from the files) or refused(error, pattern)
ROWS = [
    ("bc-view-is-its-build", lambda t: unleaked(view_for(GCM, BC, with_providers(t)), BC),
     lambda t: yaml_entry(t / "algorithms", "cipher.secret", GCM, BC, with_providers(t))),
    ("bc-tag-lengths", lambda t: next(r for r in view_for(GCM, BC, with_providers(t))["optional"] if r["name"] == "tagBits")["accepted"], BC_TAGS),
    *((f"unknown-build-{p}", lambda t, p=p: view_for(GCM, p, with_providers(t)), refused(ProviderBuildError, "provider_build_unknown"))
      for p in ["NoSuchProvider", "BC", "bc 1.79", "BC 1.79", "AndroidOpenSSL", "AndroidOpenSSL @ android-99"]),
    ("no-provider-is-the-base", lambda t: unleaked(view_for(GCM, None, with_providers(t)), None),
     lambda t: yaml_entry(t / "algorithms", "cipher.secret", GCM, catalogue=with_providers(t))),
    ("bundled-bc-resolves", lambda _t: provider_builds().resolve("BundledBC"), "BundledBC @ org.bouncycastle:bcprov-jdk18on:1.79"),
    ("bundled-conscrypt-resolves", lambda _t: provider_builds().resolve("BundledConscrypt"), CONSCRYPT),
    ("build-keeps-key-iv-input", lambda _t: {"secretKey", "iv", "input"} <= required_names(PBE256, OPENSSL), True),
    ("build-drops-password-rows", lambda _t: {"password", "salt", "iterationCount"} & required_names(PBE256, OPENSSL), set()),
    ("base-key-is-password", lambda _t: view_for(PBE256)["contract"]["key"], "password"),
    ("build-key-is-app", lambda _t: (view_for(PBE256, OPENSSL)["contract"]["key"], view_for(PBE256, OPENSSL)["contract"]["output"]), ("app", CBC_OUTPUT)),
    *((f"real-entry-{i}", lambda _t, f=f, i=i: view_for(i, OPENSSL), lambda _t, f=f, i=i: yaml_entry(DIRECTORY, f, i, OPENSSL))
      for f, i in [("digest.none", "MessageDigest|SHA-256"), ("signature.pair", "Signature|SHA256withRSA/PSS"),
                   ("cipher.secret", "Cipher|PBEWithHmacSHA1AndAES_128"), ("keypairgen.none", "KeyPairGenerator|XWING")]),
    ("unknown-id", lambda _t: view_for("Cipher|NOPE"), refused(AlgorithmsError, "algorithm_unknown: .*in no catalogue")),
    ("id-in-one-catalogue", lambda _t: view_for(WRAP), lambda _t: yaml_entry(DIRECTORY, "cipher.secret", WRAP)),
    ("id-in-two-catalogues", lambda _t: view_for(WRAP, None, twice()), refused(AlgorithmsError, "algorithm_unknown: .*in 2 catalogues")),
    ("keystore-behaviour-registered-key", lambda _t: view_for("KeyGenerator|AES", KEYSTORE)["key"]["origin"], "provider"),
    ("keystore-behaviour-ecdh-33", lambda _t: view_for("KeyAgreement|ECDH", "AndroidKeyStore @ android-33")["contract"]["key"], "provider"),
    ("keystore-behaviour-ecdh-26", lambda _t: view_for("KeyAgreement|ECDH", KEYSTORE)["key"]["origin"], "app"),
    ("workaround-chacha-app-key", lambda _t: view_for("Cipher|ChaCha20", WORKAROUND.format(33))["key"]["origin"], "app"),
    ("behaviour-field-skipped", lambda _t: "contract" in view_for("Cipher|RSA/ECB/OAEPPadding", WORKAROUND.format(26)), False),
    *((f"pkcs1-provider-key-{api}", lambda _t, api=api: view_for("Cipher|RSA/ECB/PKCS1Padding", WORKAROUND.format(api))["key"]["origin"], "provider")
      for api in (26, 30, 33, 36)),
    ("deviation-reaches-conscrypt", lambda _t: (view_for(PBE, CONSCRYPT)["contract"]["output"], view_for(PBE, CONSCRYPT)["key"]["bytes"]), (CBC_OUTPUT, [16])),
    ("sunjce-keeps-password", lambda _t: view_for(PBE, "SunJCE @ jdk-25")["contract"]["key"], "password"),
    ("nested-recipe-roles", lambda _t: recipes().roles("jca.pssSpec"), {"digest", "mgf1", "saltBytes"}),
    ("list-groups", lambda _t: list_groups(), lambda _t: [{"id": g, "description": Families.load().by_id[g].description, "exemplars": raw["exemplars"]}
                                                          for g, raw in yaml.safe_load(GROUPS.read_text())["groups"].items()]),
    ("get-group-first-page", lambda _t: get_group("cipher.pair", items=3), lambda _t: {"id": "cipher.pair", "members": pair_ids()[:3],
                                                                                       "remaining": len(pair_ids()) - 3}),
    ("get-group-after-cursor", lambda _t: get_group("cipher.pair", items=3, after=pair_ids()[2])["members"], lambda _t: pair_ids()[3:6]),
    ("get-group-whole", lambda _t: get_group("cipher.pair", items=len(pair_ids())), lambda _t: {"id": "cipher.pair", "members": pair_ids(), "remaining": 0}),
    ("get-group-default-page", lambda _t: get_group("cipher.pair")["members"], lambda _t: pair_ids()[:10]),
    ("cursor-case-folded", lambda _t: get_group("cipher.pair", items=2, after=pair_ids()[0].upper())["members"], lambda _t: pair_ids()[1:3]),
    ("unidentified-group-empty", lambda _t: get_group("unidentified"), {"id": "unidentified", "members": [], "remaining": 0}),
    ("unknown-group", lambda _t: get_group("cipher.nope"), refused(AlgorithmsError, "algorithm_unknown")),
    ("unknown-cursor", lambda _t: get_group("cipher.pair", after="Cipher|NOPE"), refused(AlgorithmsError, "algorithm_unknown")),
    *((f"page-size-{items!r}", lambda _t, items=items: get_group("cipher.pair", items=items), refused(AlgorithmsError, "algorithm_unknown: items"))
      for items in [0, -1, 2.5, True, "3"]),
]


@pytest.mark.parametrize("read, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_catalogue_read(tmp_path, read, expected):
    if isinstance(expected, refused):
        with pytest.raises(expected[0], match=expected[1]):
            read(tmp_path)
    else:
        assert read(tmp_path) == (expected(tmp_path) if callable(expected) else expected)


def test_a_view_is_a_copy_the_caller_cannot_change_the_catalogue_through(tmp_path):
    catalogue = with_providers(tmp_path)
    view_for(GCM, BC, catalogue)["optional"][0]["accepted"].append(1)
    assert view_for(GCM, BC, catalogue)["optional"][0]["accepted"] == BC_TAGS
