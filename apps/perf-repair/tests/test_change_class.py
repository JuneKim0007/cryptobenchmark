from dataclasses import replace

import pytest

from perfrepair.catalog.types import Types, types
from perfrepair.dto.change import CHANGES, REJECT_REASONS, admits
from perfrepair.dto.lifecycle import BOUNDED, Lifecycle, Requirement, Settled
from perfrepair.dto.site import Scope, scope_id
from cryptobench.shared.catalogue import key_types
from cryptobench.shared.catalogue.types import Properties, Strength, TypeRow
from perfrepair.result import candidates, change
from perfrepair.result.change import Candidate, needs_review, reach

TYPES = Types({}, {"blockKey": {128: 128, 256: 256}}, frozenset({"digest", "ciphertext"}))


def row(name, kind="digest", *, auth=False, det=True, nonce="none", params="none", out=32, key="none",
        strength=Strength(bits=128), min_sdk=1) -> TypeRow:
    return TypeRow("fam", name, kind, Properties(auth, det, nonce, params, out, key), strength, "S", min_sdk, "S")


def scope(sinks=("return",), params_origin=None, key_source="unknown", key_size=None) -> Scope:
    reqs = (Requirement("parameters", params_origin, 3, 4),) if params_origin else ()
    return Scope(scope_id("app", "A.java", "f", 3, "TypeA.getInstance"), "app", "A.java", 3, "TypeA.getInstance", "f", 1, 9,
                 "TypeA", "ALG-A", "P1", "default", key_size, None, tuple(sinks), key_source,
                 Lifecycle(BOUNDED, (), "local", (), reqs))


def cand(r, measured=True, bundled=False, lowers=False) -> Candidate:
    return Candidate(f"TypeA|{r.canonical}|P1", r, measured, bundled, lowers)


def classify(types, s, current, c, min_sdk):
    """Each side's key type is its row's: the fixture's names have no catalogue entry."""
    keys = tuple(frozenset({r.properties.keyType}) if r is not None else None for r in (current, c.row))
    return change.classify(types, s, current, c, min_sdk, keys)


WEAK, STRONG = row("HASH-A", out=16, strength=Strength(bits=0)), row("HASH-B", out=32, strength=Strength(bits=128))


def cipher(name, kind="ciphertext", **kw):
    return row(name, kind, det=kw.pop("det", False), **kw)


def changed(a, name, **properties):
    return replace(a, canonical=name, properties=replace(a.properties, **properties))


def settled_scope():
    s = scope(("local",))
    req = Requirement("parameters", "field", 3, 4, (), Settled("generated", 2))
    return replace(s, lifecycle=replace(s.lifecycle, requirements=(req,)))


FIELD_HELD = replace(scope(("local",)), lifecycle=Lifecycle("partially_bounded", ("field",), "field"))
IV = cipher("C-A", nonce="unique", params="iv", key="K")
NONCE = cipher("C-A", nonce="unpredictable", params="iv", key="K")
BLOCK = cipher("C-A", nonce="unpredictable", params="iv", key="K", strength=Strength(key="blockKey"))
AEAD = cipher("C-A", "aead_ciphertext", auth=True, nonce="unique", params="gcm", key="K")
DET = row("C-A", "ciphertext", key="K")
SIG = row("S-A", "signature", auth=True, key="K")
AES = frozenset({"AES"})


# id, the scope, the current row, the candidate, the app's minSdk, both sides' key types (None: each row's own),
# what classify gives: {change, reasons (a set), and any diff field}
CLASSES = [
    ("a-longer-stronger-digest-returned-is-a-local-edit", scope(), WEAK, cand(STRONG), 21, None,
     {"change": "local-edit", "output": "bytes", "input": "same", "key": "same", "reach": "return"}),
    *((f"an-output-that-leaves-the-function-is-a-migration-{'-'.join(sinks)}", scope(sinks), WEAK, cand(STRONG), 21, None,
       {"change": "migration", "reach": reached})
      for sinks, reached in ((("persist",), "persist"), (("network",), "persist"), (("unknown",), "unknown"), (("local", "persist"), "persist"))),
    ("an-object-a-field-holds-reads-unknown-reach-even-with-local-sinks", FIELD_HELD, WEAK, cand(STRONG), 21, None,
     {"change": "migration", "reach": "unknown"}),
    ("a-key-type-change-is-a-migration", scope(("local",)), row("MAC-A", "tag", auth=True, key="K1"), cand(row("MAC-B", "tag", auth=True, key="K2")),
     21, None, {"change": "migration", "key": "type"}),
    ("two-spellings-of-one-key-type-are-no-key-change", scope(("local",)), row("MAC-A", "tag", auth=True, key="HmacSHA256"),
     cand(row("MAC-B", "tag", auth=True, key="HMAC")), 21, None, {"key": "same"}),
    ("a-key-size-change-of-a-key-made-elsewhere-is-a-migration", scope(("local",), key_size=128), BLOCK,
     cand(replace(BLOCK, canonical="C-B", strength=Strength(bits=256))), 21, None, {"change": "migration"}),
    ("a-key-size-change-of-a-key-made-in-the-function-is-local", scope(("local",), key_source="generated", key_size=128), BLOCK,
     cand(replace(BLOCK, canonical="C-B", strength=Strength(bits=256))), 21, None, {"change": "local-edit", "key": "size"}),
    ("a-different-output-kind-is-a-migration", scope(("local",), params_origin="generated"), IV,
     cand(replace(changed(IV, "C-B", authenticated=True), outputKind="aead_ciphertext")), 21, None, {"change": "migration", "output": "kind"}),
    *((f"a-changed-parameter-shape-{origin}", scope(("local",), params_origin=origin), IV, cand(changed(IV, "C-B", parameters="other")), 21, None,
       {"change": "local-edit" if want == "reshaped" else "migration", "input": want})
      for origin, want in (("generated", "reshaped"), ("literal", "reshaped"), ("derived", "reshaped"), ("parameter", "new_parameter"),
                           (None, "new_parameter"))),
    ("a-parameter-the-current-call-never-passes-is-new", scope(("local",)), cipher("C-A", key="K"),
     cand(changed(cipher("C-A", key="K"), "C-B", parameters="iv")), 21, None, {"input": "new_parameter"}),
    ("a-settled-origin-counts-for-the-parameter", settled_scope(), NONCE, cand(changed(NONCE, "C-B", nonceRequired="unique")), 21, None,
     {"change": "local-edit"}),
    ("deterministic-lost-on-an-output-not-compared-is-allowed", scope(), SIG, cand(changed(SIG, "S-B", deterministic=False)), 21, None,
     {"change": "local-edit"}),
    ("a-late-name-the-app-bundles", scope(), WEAK, cand(replace(STRONG, minSdk=28), bundled=True), 21, None, {"change": "local-edit"}),
    ("a-name-in-every-release-needs-no-app-min-sdk", scope(), WEAK, cand(replace(STRONG, minSdk=1)), None, None, {"change": "local-edit"}),
    ("a-family-candidate-only-the-harness-has-is-a-migration-that-adds-a-dependency", scope(("local",)), WEAK,
     Candidate("TypeA|HASH-B|P9", STRONG, True, False, False, True), 21, None, {"change": "migration", "addsDependency": True}),
    ("a-key-type-its-builds-give-alike-is-compared-not-the-row-s", scope(("local",)), row("ALG-A", "ciphertext", key="PBE"),
     cand(row("ALG-B", "ciphertext", key="AES")), 21, (AES, AES), {"key": "same"}),
    *((f"a-key-type-no-one-value-states-{reason}", scope(("local",)), row("ALG-A", "ciphertext", key="AES"),
       cand(row("ALG-B", "ciphertext", key="AES", out=48)), 21, (AES, theirs), {"change": "migration", "key": "type"})
      for theirs, reason in ((frozenset({"AES", "DES"}), "key_type_per_build"), (frozenset(), "key_type_unknown"))),
    ("reject-strength-below", scope(), STRONG, cand(WEAK), 21, None, {"change": "rejected", "reasons": {"strength_below"}}),
    ("reject-strength-unknown", scope(), WEAK, cand(replace(STRONG, strength=Strength())), 21, None, {"change": "rejected", "reasons": {"strength_unknown"}}),
    ("reject-strength-unknown-without-the-key-size", scope(("local",)), cipher("C-A", key="K", strength=Strength(key="blockKey")),
     cand(replace(cipher("C-A", key="K", strength=Strength(key="blockKey")), canonical="C-B", strength=Strength(bits=256))), 21, None,
     {"change": "rejected", "reasons": {"strength_unknown"}}),
    ("reject-authenticated-lost", scope(("local",), params_origin="generated"), AEAD,
     cand(cipher("C-B", nonce="unique", params="gcm", key="K")), 21, None, {"change": "rejected", "reasons": {"authenticated_lost"}}),
    ("reject-deterministic-lost-where-relied-on", scope(), DET, cand(changed(DET, "C-B", deterministic=False)), 21, None,
     {"change": "rejected", "reasons": {"deterministic_lost"}}),
    *((f"reject-a-stricter-nonce-unless-the-iv-is-generated-{origin}", scope(("local",), params_origin=origin), NONCE,
       cand(changed(NONCE, "C-B", nonceRequired="unique")), 21, None, {"change": "rejected", "reasons": {"nonce_not_generated"}})
      for origin in ("literal", "parameter", None)),
    ("reject-unavailable-at-the-app-min-sdk", scope(), WEAK, cand(replace(STRONG, minSdk=28)), 21, None, {"change": "rejected", "reasons": {"unavailable"}}),
    ("reject-availability-unknown-of-the-name", scope(), WEAK, cand(replace(STRONG, minSdk=None)), 21, None,
     {"change": "rejected", "reasons": {"availability_unknown"}}),
    ("reject-availability-unknown-of-the-app", scope(), WEAK, cand(replace(STRONG, minSdk=2)), None, None,
     {"change": "rejected", "reasons": {"availability_unknown"}}),
    ("reject-not-measured", scope(), WEAK, cand(STRONG, measured=False), 21, None, {"change": "rejected", "reasons": {"not_measured"}}),
    ("reject-deprecated", scope(), WEAK, cand(STRONG, lowers=True), 21, None, {"change": "rejected", "reasons": {"deprecated"}}),
    ("reject-a-current-of-unknown-type", scope(), None, cand(STRONG), 21, None, {"change": "rejected", "reasons": {"type_unknown"}}),
    ("reject-a-candidate-of-unknown-type", scope(), WEAK, Candidate("TypeA|X|P1", None, True, False, False), 21, None,
     {"change": "rejected", "reasons": {"type_unknown"}}),
    ("reasons-accumulate", scope(), STRONG, cand(replace(WEAK, minSdk=None), measured=False, lowers=True), 21, None,
     {"change": "rejected", "reasons": {"strength_below", "availability_unknown", "not_measured", "deprecated"}}),
]


@pytest.mark.parametrize("s, current, candidate, min_sdk, keys, want", [pytest.param(*row_[1:], id=row_[0]) for row_ in CLASSES])
def test_classify(s, current, candidate, min_sdk, keys, want):
    c = change.classify(TYPES, s, current, candidate, min_sdk, keys) if keys else classify(TYPES, s, current, candidate, min_sdk)
    found = {"change": c.change, "reasons": set(c.reasons)}
    if c.diff:
        found.update({f: getattr(c.diff, f) for f in want if f not in found})
    assert {k: found.get(k) for k in want} == want
    assert set(c.reasons) <= set(REJECT_REASONS)


@pytest.mark.parametrize("sinks, reached", [(("local",), "local"), (("local", "return"), "return"), (("network",), "persist")])
def test_reach(sinks, reached):
    assert reach(scope(sinks)) == reached


def test_an_object_a_field_holds_reads_unknown_reach():
    assert reach(FIELD_HELD) == "unknown"


@pytest.mark.parametrize("top, admitted", [("local-edit", [True, True, False]), ("migration", [True, True, True])])
def test_max_change_admits_its_class_and_those_before_it(top, admitted):
    assert [admits(top, c) for c in CHANGES] == admitted and not admits(top, "rejected")


@pytest.mark.parametrize("theirs, review", [(frozenset({"AES", "DES"}), {"key_type_per_build"}), (frozenset(), {"key_type_unknown"}), (AES, set())],
                         ids=["builds-disagree", "no-build-states-it", "builds-agree"])
def test_a_key_type_no_one_value_states_is_a_key_change_a_person_reviews(theirs, review):
    a, b = row("ALG-A", "ciphertext", key="AES"), row("ALG-B", "ciphertext", key="AES", out=48)
    c = change.classify(TYPES, scope(("local",)), a, cand(b), 21, (AES, theirs))
    assert {"key_type_per_build", "key_type_unknown"} & set(needs_review(scope(("local",)), c.diff, a, b, (AES, theirs))) == review


def test_a_family_reads_each_item_s_key_types_once_on_its_provider_s_builds(monkeypatch):
    read = []
    monkeypatch.setattr(candidates, "entry_of", lambda t, n: read.append(n) or key_types.entry_of(t, n))
    items = ["Cipher|PBEWithHmacSHA256AndAES_128|AndroidOpenSSL", "Cipher|PBEWithHmacSHA256AndAES_128|SunJCE",
             "Cipher|AES/CBC/PKCS5Padding|AndroidOpenSSL", "Cipher|NoSuch|P"]
    canonical = {q: q.split("|")[1] for q in items}
    f = candidates.Family({q: "cipher.secret" for q in items}, canonical, types(), 21)
    want = [{"AES"}, {"PBEWithHmacSHA256AndAES_128"}, {"AES"}, None]
    assert [f.key_types(q) for q in items] == want and [f.key_types(q) for q in items] == want
    assert len(read) == 3


def test_a_family_s_key_types_keep_no_row_no_entry_and_disagreeing_builds_apart(monkeypatch):
    items = ["Cipher|NoSuch|P", "Cipher|AES/GCM/NoPadding|P", "Cipher|AES/CBC/PKCS5Padding|Split", "Cipher|AES/CBC/PKCS5Padding|SunJCE"]
    monkeypatch.setattr(candidates, "entry_of", lambda t, n: None if n == "AES/GCM/NoPadding" else key_types.entry_of(t, n))
    real = candidates.build_key_types
    monkeypatch.setattr(candidates, "build_key_types", lambda entry, provider: frozenset({"AES", "DES"}) if provider == "Split" else real(entry, provider))
    f = candidates.Family({q: "cipher.secret" for q in items}, {q: q.split("|")[1] for q in items}, types(), 21)
    assert [f.key_types(q) for q in items] == [None, frozenset(), {"AES", "DES"}, {"AES"}]

